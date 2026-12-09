use nsl_core::*;
use nsl_ir::{NsoCodec, NsoLimits};
use nsl_package::*;
use nsl_source::{
    Lexer, ParseLimits, ParseMode, Parser, SourceFile, SourceLanguageVersion, TokenKind,
};
use sha2::{Digest, Sha256};

const SEEDS: [u64; 8] = [
    0x28a949e013040001,
    0x28a949e013040002,
    0x28a949e013040003,
    0x28a949e013040004,
    0x28a949e013040005,
    0x28a949e013040006,
    0x28a949e013040007,
    0x28a949e013040008,
];
const ROUNDS: usize = 1024;
struct Random(u64);
impl Random {
    fn next(&mut self, bound: usize) -> usize {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 7;
        self.0 ^= self.0 << 17;
        (self.0 % bound as u64) as usize
    }
}
fn mutate(original: &[u8], rng: &mut Random, round: usize, maximum: usize) -> Vec<u8> {
    let mut bytes = original.to_vec();
    // Exact originals are positive controls, not just a sea of rejected bytes.
    if round.is_multiple_of(32) {
        return bytes;
    }
    for _ in 0..=round % 8 {
        let at = rng.next(bytes.len() + 1);
        match rng.next(5) {
            0 if at < bytes.len() => {
                bytes[at] ^= 1 << rng.next(8);
            }
            1 => {
                bytes.truncate(at);
            }
            2 if bytes.len() < maximum => {
                bytes.insert(at, rng.next(256) as u8);
            }
            3 if at < bytes.len() => {
                bytes.remove(at);
            }
            _ => {}
        }
    }
    assert!(bytes.len() <= maximum);
    bytes
}
fn observe(hash: &mut Sha256, input: &[u8], outcome: &str) {
    hash.update((input.len() as u64).to_be_bytes());
    hash.update(input);
    hash.update((outcome.len() as u64).to_be_bytes());
    hash.update(outcome.as_bytes());
}
fn report(name: &str, count: usize, accepted: usize, digest: &[u8]) {
    let hex = digest
        .iter()
        .map(|v| format!("{v:02x}"))
        .collect::<String>();
    println!(
        "R13-S04-CAMPAIGN {{\"name\":\"{name}\",\"inputs\":{count},\"accepted\":{accepted},\"rejected\":{},\"sha256\":\"{hex}\"}}",
        count - accepted
    );
}
#[test]
fn expanded_source_campaign_replays_exactly_with_utf8_spans_and_explicit_modes() {
    let fragments: [&[u8]; 6] = [
        b"",
        b"let x = 1; emit { x: x; }",
        b"include \"a.ns\";",
        b"let x = (((1 + 2) * 3));",
        "let 값 = ٣s; // 😀\r\n".as_bytes(),
        b"approve A { message \"review\"; } let x = write T.Update(v=1) approved_by A;",
    ];
    let mut previous = None;
    for _ in 0..2 {
        let mut hash = Sha256::new();
        let mut accepted = 0;
        let mut count = 0;
        for seed in SEEDS {
            let mut rng = Random(seed);
            for round in 0..ROUNDS {
                let base = fragments[rng.next(fragments.len())];
                let body = mutate(base, &mut rng, round, 2048);
                for version in [SourceLanguageVersion::V0_1, SourceLanguageVersion::V0_2] {
                    let text = String::from_utf8_lossy(&body);
                    let root = format!(
                        "language NSL \"{}\"; skill F {{ version \"1\"; risk READ_ONLY; {text} }}",
                        if version == SourceLanguageVersion::V0_1 {
                            "0.1"
                        } else {
                            "0.2"
                        }
                    );
                    for (input, mode) in [
                        (
                            &body[..],
                            ParseMode::IncludeFragment {
                                language_version: version,
                            },
                        ),
                        (root.as_bytes(), ParseMode::RootSkill),
                    ] {
                        count += 1;
                        let source = match SourceFile::from_bytes("fuzz.ns", input, Some("release"))
                        {
                            Ok(s) => s,
                            Err(e) => {
                                assert!(std::str::from_utf8(input).is_err());
                                observe(&mut hash, input, &format!("{e:?}"));
                                continue;
                            }
                        };
                        if let Ok(scan) = Lexer::scan(&source, version) {
                            assert_eq!(scan.tokens.last().unwrap().kind, TokenKind::Eof);
                            for token in &scan.tokens {
                                let start = token.span.start().offset();
                                let end = token.span.end().offset();
                                assert!(start <= end && end <= source.text().chars().count());
                                let expected = source
                                    .text()
                                    .chars()
                                    .skip(start)
                                    .take(end - start)
                                    .collect::<String>();
                                assert_eq!(expected, token.lexeme);
                                assert_eq!(token.span.source_id(), source.source_id());
                            }
                        }
                        let parsed = Parser::parse(
                            &source,
                            mode,
                            ParseLimits {
                                max_nesting: round % 17,
                            },
                        );
                        accepted += usize::from(parsed.is_ok());
                        observe(&mut hash, input, &format!("{parsed:?}"));
                    }
                }
            }
        }
        let result = (count, accepted, hash.finalize().to_vec());
        assert_eq!(count, 32768);
        assert!(accepted > 0 && accepted < count);
        if let Some(old) = &previous {
            assert_eq!(&result, old);
        } else {
            previous = Some(result.clone());
        }
        report("source", count, accepted, &result.2);
    }
}
fn limits() -> NspCodecLimits {
    NspCodecLimits {
        archive: NspLimits {
            max_package_bytes: 65536,
            max_members: 16,
            max_member_bytes: 49152,
            max_total_uncompressed_bytes: 65536,
        },
        manifest: JsonLimits {
            max_bytes: 49152,
            max_depth: 32,
            max_nodes: 8192,
        },
        nso: NsoLimits {
            max_bytes: 49152,
            max_depth: 32,
            max_nodes: 8192,
        },
    }
}
#[test]
fn expanded_nso_package_campaign_replays_with_canonical_roundtrip_and_no_authentication() {
    let artifacts: [&[u8]; 2] = [
        include_bytes!("../../../compatibility/v0_2_1/nso/ir-1-0-canonical/expected.nso"),
        include_bytes!("../../../compatibility/v0_2_1/nso/ir-1-1-canonical/expected.nso"),
    ];
    let built = artifacts
        .iter()
        .map(|a| NspBuilder::build(&[*a], limits()).unwrap())
        .collect::<Vec<_>>();
    let mut previous = None;
    for _ in 0..2 {
        let mut hash = Sha256::new();
        let mut count = 0;
        let mut accepted = 0;
        for seed in SEEDS {
            let mut rng = Random(seed);
            for round in 0..ROUNDS {
                let index = rng.next(2);
                let nso = mutate(artifacts[index], &mut rng, round, 65536);
                let result = NsoCodec::decode(&nso, limits().nso);
                if let Ok(skill) = &result {
                    let encoded = NsoCodec::encode_with_limits(skill, limits().nso).unwrap();
                    assert_eq!(NsoCodec::decode(&encoded, limits().nso).unwrap(), *skill);
                    accepted += 1;
                }
                observe(&mut hash, &nso, &format!("{result:?}"));
                count += 1;
                let package = mutate(built[index].data(), &mut rng, round, 65536);
                let result = NspCodec::decode(&package, limits());
                if let Ok(decoded) = &result {
                    let encoded = NspCodec::encode(decoded, limits()).unwrap();
                    assert_eq!(
                        NspCodec::decode(encoded.data(), limits()).unwrap(),
                        *decoded
                    );
                    // Content decoding does not mint package trust.
                    assert!(
                        NspVerifier::new(NspVerificationPolicy::production(), limits(), None)
                            .verify(&package)
                            .is_err()
                    );
                    accepted += 1;
                }
                observe(&mut hash, &package, &format!("{result:?}"));
                count += 1;
            }
        }
        let result = (count, accepted, hash.finalize().to_vec());
        assert_eq!(count, 16384);
        assert!(accepted > 0 && accepted < count);
        if let Some(old) = &previous {
            assert_eq!(&result, old);
        } else {
            previous = Some(result.clone());
        }
        report("nso_package", count, accepted, &result.2);
    }
}

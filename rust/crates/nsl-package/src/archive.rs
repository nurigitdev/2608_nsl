use super::*;
use std::{collections::BTreeSet, io::Cursor};
use zip::{CompressionMethod, System, read::Config, unstable::read::ZipIterable};
fn invalid() -> NspError {
    error(
        NspErrorKind::InvalidArchive,
        "$.archive",
        "invalid NSP ZIP archive",
    )
}
pub(super) fn path(p: &str) -> Result<()> {
    if p.is_empty()
        || !p.is_ascii()
        || p.bytes().any(|b| b"\\\0:".contains(&b))
        || p.split('/').any(|s| matches!(s, "" | "." | ".."))
    {
        return Err(error(
            NspErrorKind::UnsafeMemberPath,
            "$.members",
            "unsafe member path",
        ));
    }
    Ok(())
}
fn get(bytes: &[u8], offset: usize, n: usize) -> Result<&[u8]> {
    bytes
        .get(offset..offset.checked_add(n).ok_or_else(invalid)?)
        .ok_or_else(invalid)
}
fn u16_at(b: &[u8], i: usize) -> Result<usize> {
    Ok(u16::from_le_bytes(get(b, i, 2)?.try_into().expect("two bytes")) as usize)
}
pub(super) fn read(bytes: &[u8], l: NspLimits) -> Result<BTreeMap<String, Vec<u8>>> {
    if bytes.len() > l.max_package_bytes {
        return Err(limit("$.archive"));
    }
    // Match CPython's last EOCD candidate, including truncated trailing records.
    let window = &bytes[bytes.len().saturating_sub(65_558)..];
    let end = window
        .windows(4)
        .rposition(|w| w == b"PK\x05\x06")
        .ok_or_else(invalid)?;
    if window.len() - end < 22 {
        return Err(invalid());
    }
    let mut archive =
        ZipIterable::try_new(Cursor::new(bytes), Config::default()).map_err(|_| invalid())?;
    if archive.len() > l.max_members {
        return Err(limit("$.members"));
    }
    let entries = archive
        .files()
        .map_err(|_| invalid())?
        .collect::<std::result::Result<Vec<_>, _>>()
        .map_err(|_| invalid())?;
    let mut names = BTreeSet::new();
    for entry in &entries {
        if !names.insert(entry.name_raw()) {
            return Err(invalid());
        }
    }
    let mut total = 0u64;
    for entry in &entries {
        let p = std::str::from_utf8(entry.name_raw()).map_err(|_| {
            error(
                NspErrorKind::UnsafeMemberPath,
                "$.members",
                "non-ASCII member path",
            )
        })?;
        path(p)?;
        let file_type = (entry.external_attributes() >> 16) & 0o170000;
        if p.ends_with('/')
            || (entry.system() == System::Unix && !matches!(file_type, 0 | 0o100000))
        {
            return Err(error(
                NspErrorKind::UnsafeMemberPath,
                "$.members",
                "member must be a regular file",
            ));
        }
        if entry.encrypted() || entry.compression() != CompressionMethod::Stored {
            return Err(invalid());
        }
        if entry.size() > l.max_member_bytes as u64 {
            return Err(limit("$.member"));
        }
        total = total
            .checked_add(entry.size())
            .filter(|&s| s <= l.max_total_uncompressed_bytes as u64)
            .ok_or_else(|| limit("$.members"))?;
    }
    let mut boundaries = entries.iter().map(|e| e.header_start()).collect::<Vec<_>>();
    boundaries.extend(entries.iter().map(|e| e.central_header_start()));
    boundaries.sort_unstable();
    boundaries.dedup();
    let mut result = BTreeMap::new();
    for entry in &entries {
        let start = usize::try_from(entry.header_start()).map_err(|_| invalid())?;
        if get(bytes, start, 4)? != b"PK\x03\x04" {
            return Err(invalid());
        }
        let name_len = u16_at(bytes, start + 26)?;
        let extra_len = u16_at(bytes, start + 28)?;
        if get(bytes, start + 30, name_len)? != entry.name_raw() {
            return Err(invalid());
        }
        let body = start
            .checked_add(30)
            .and_then(|n| n.checked_add(name_len))
            .and_then(|n| n.checked_add(extra_len))
            .ok_or_else(invalid)?;
        let compressed = usize::try_from(entry.compressed_size()).map_err(|_| invalid())?;
        let end = body.checked_add(compressed).ok_or_else(invalid)?;
        let boundary = boundaries
            .iter()
            .copied()
            .find(|&b| b > entry.header_start())
            .unwrap_or(bytes.len() as u64);
        if end as u64 > boundary {
            return Err(invalid());
        }
        // Like zipfile, central metadata is authoritative. Local CRC/size/method/
        // encryption discrepancies do not introduce an extra admission policy.
        let data = get(bytes, body, compressed.min(entry.size() as usize))?;
        if crc32fast::hash(data) != entry.crc32() {
            return Err(invalid());
        }
        result.insert(
            std::str::from_utf8(entry.name_raw())
                .expect("admitted ASCII")
                .into(),
            data.to_vec(),
        );
    }
    Ok(result)
}
fn le16(v: usize, out: &mut Vec<u8>) -> Result<()> {
    out.extend(
        u16::try_from(v)
            .map_err(|_| limit("$.archive"))?
            .to_le_bytes(),
    );
    Ok(())
}
fn le32(v: usize, out: &mut Vec<u8>) -> Result<()> {
    out.extend(
        u32::try_from(v)
            .map_err(|_| limit("$.archive"))?
            .to_le_bytes(),
    );
    Ok(())
}
pub(super) fn write(members: &[(String, Vec<u8>)], l: NspLimits) -> Result<Vec<u8>> {
    if members.len() > l.max_members {
        return Err(limit("$.members"));
    }
    let mut total = 0usize;
    let mut size = 22usize;
    for (name, data) in members {
        path(name)?;
        if data.len() > l.max_member_bytes {
            return Err(limit("$.member"));
        }
        total = total
            .checked_add(data.len())
            .filter(|&n| n <= l.max_total_uncompressed_bytes)
            .ok_or_else(|| limit("$.members"))?;
        size = size
            .checked_add(76 + 2 * name.len())
            .and_then(|n| n.checked_add(data.len()))
            .filter(|&n| n <= l.max_package_bytes)
            .ok_or_else(|| limit("$.archive"))?;
    }
    let mut out = Vec::with_capacity(size);
    let mut central = Vec::new();
    for (name, data) in members {
        let offset = out.len();
        let crc = crc32fast::hash(data);
        out.extend(b"PK\x03\x04");
        le16(20, &mut out)?;
        le16(0, &mut out)?;
        le16(0, &mut out)?;
        le16(0, &mut out)?;
        le16(33, &mut out)?;
        out.extend(crc.to_le_bytes());
        le32(data.len(), &mut out)?;
        le32(data.len(), &mut out)?;
        le16(name.len(), &mut out)?;
        le16(0, &mut out)?;
        out.extend(name.as_bytes());
        out.extend(data);
        central.extend(b"PK\x01\x02");
        le16(788, &mut central)?;
        le16(20, &mut central)?;
        le16(0, &mut central)?;
        le16(0, &mut central)?;
        le16(0, &mut central)?;
        le16(33, &mut central)?;
        central.extend(crc.to_le_bytes());
        le32(data.len(), &mut central)?;
        le32(data.len(), &mut central)?;
        le16(name.len(), &mut central)?;
        le16(0, &mut central)?;
        le16(0, &mut central)?;
        le16(0, &mut central)?;
        le16(0, &mut central)?;
        central.extend((0o100644u32 << 16).to_le_bytes());
        le32(offset, &mut central)?;
        central.extend(name.as_bytes());
    }
    let offset = out.len();
    let count = members.len();
    out.extend(&central);
    out.extend(b"PK\x05\x06");
    le16(0, &mut out)?;
    le16(0, &mut out)?;
    le16(count, &mut out)?;
    le16(count, &mut out)?;
    le32(central.len(), &mut out)?;
    le32(offset, &mut out)?;
    le16(0, &mut out)?;
    Ok(out)
}

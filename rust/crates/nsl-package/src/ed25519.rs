//! Raw-key Ed25519 adapter. Backend representations never cross this boundary.
use ed25519_dalek::{Signature, Signer, SigningKey, VerifyingKey};
use std::{collections::BTreeMap, fmt};

pub const NSP_SIGNATURE_ALGORITHM: &str = "Ed25519";

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum NspCryptoErrorKind {
    InvalidKeyId,
    InvalidPrivateKey,
    InvalidPublicKey,
    SigningFailed,
}
/// Codeless adapter error: never retains a key, message or backend error chain.
#[derive(Clone, Debug, Eq, PartialEq)]
pub struct NspCryptoError {
    pub kind: NspCryptoErrorKind,
    pub path: &'static str,
}
impl fmt::Display for NspCryptoError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "invalid Ed25519 input at {}: {:?}", self.path, self.kind)
    }
}
impl std::error::Error for NspCryptoError {}

pub trait NspSigner {
    fn algorithm(&self) -> &str;
    fn key_id(&self) -> &str;
    fn sign(&self, message: &[u8]) -> Result<[u8; 64], NspCryptoError>;
}
pub trait NspSignatureVerifier {
    fn verify(&self, algorithm: &str, key_id: &str, message: &[u8], signature: &[u8]) -> bool;
}

/// Imports exactly a 32-byte seed. No PEM/DER, RNG or keypair conversion.
/// The backend zeroizes its owned signing key on drop. Debug omits all fields.
pub struct Ed25519PackageSigner {
    key_id: String,
    key: SigningKey,
}
impl Ed25519PackageSigner {
    pub fn new(key_id: String, private_key: &[u8]) -> Result<Self, NspCryptoError> {
        check_id(&key_id)?;
        let seed = private_key.try_into().map_err(|_| NspCryptoError {
            kind: NspCryptoErrorKind::InvalidPrivateKey,
            path: "$.private_key",
        })?;
        Ok(Self {
            key_id,
            key: SigningKey::from_bytes(seed),
        })
    }
    pub fn public_key_bytes(&self) -> [u8; 32] {
        self.key.verifying_key().to_bytes()
    }
}
impl fmt::Debug for Ed25519PackageSigner {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Ed25519PackageSigner { .. }")
    }
}
impl NspSigner for Ed25519PackageSigner {
    fn algorithm(&self) -> &str {
        NSP_SIGNATURE_ALGORITHM
    }
    fn key_id(&self) -> &str {
        &self.key_id
    }
    fn sign(&self, message: &[u8]) -> Result<[u8; 64], NspCryptoError> {
        Ok(self.key.sign(message).to_bytes())
    }
}

/// Immutable raw-key registry, not package/publisher trust evidence. Like Python,
/// its constructor accepts every 32-byte public key; point admission is deferred
/// to verification, where every backend call uses verify_strict without fallback.
pub struct Ed25519TrustStore {
    keys: BTreeMap<String, [u8; 32]>,
}
impl Ed25519TrustStore {
    pub fn new(public_keys: BTreeMap<String, Vec<u8>>) -> Result<Self, NspCryptoError> {
        let mut keys = BTreeMap::new();
        for (id, bytes) in public_keys {
            check_id(&id)?;
            let key = bytes.as_slice().try_into().map_err(|_| NspCryptoError {
                kind: NspCryptoErrorKind::InvalidPublicKey,
                path: "$.public_keys",
            })?;
            keys.insert(id, key);
        }
        Ok(Self { keys })
    }
}
impl fmt::Debug for Ed25519TrustStore {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("Ed25519TrustStore")
            .field("key_count", &self.keys.len())
            .finish()
    }
}
impl NspSignatureVerifier for Ed25519TrustStore {
    fn verify(&self, algorithm: &str, key_id: &str, message: &[u8], signature: &[u8]) -> bool {
        if algorithm != NSP_SIGNATURE_ALGORITHM {
            return false;
        }
        let Some(bytes) = self.keys.get(key_id) else {
            return false;
        };
        let Ok(signature) = Signature::from_slice(signature) else {
            return false;
        };
        let Ok(key) = VerifyingKey::from_bytes(bytes) else {
            return false;
        };
        key.verify_strict(message, &signature).is_ok()
    }
}
fn check_id(id: &str) -> Result<(), NspCryptoError> {
    // Deliberately only nonempty at the adapter constructor, as in the Oracle.
    // NSP signature_message/metadata enforce the narrower wire identifier rules.
    if id.is_empty() {
        Err(NspCryptoError {
            kind: NspCryptoErrorKind::InvalidKeyId,
            path: "$.key_id",
        })
    } else {
        Ok(())
    }
}

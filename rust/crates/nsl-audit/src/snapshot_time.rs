use crate::snapshot::{SnapshotError, SnapshotErrorKind, SnapshotResult};
use nsl_core::{Integer, UtcInstant, canonical_datetime};
use std::{fmt, str::FromStr};

pub(crate) const DAY_MICROS: i64 = 86_400_000_000;

/// A microsecond civil timestamp with an explicit fixed UTC offset. It does not
/// reinterpret the UTC-only security/evidence UtcInstant public contract.
#[derive(Clone, Eq)]
pub struct SnapshotTime {
    civil: UtcInstant,
    offset: i64,
    zone: String,
}
impl PartialEq for SnapshotTime {
    fn eq(&self, other: &Self) -> bool {
        self.absolute_microseconds() == other.absolute_microseconds()
    }
}
impl SnapshotTime {
    pub fn absolute_microseconds(&self) -> i64 {
        self.civil.ordinal_microseconds() - self.offset
    }
    pub fn checked_add_days(&self, days: &Integer) -> SnapshotResult<Self> {
        let fail = || SnapshotError::new(SnapshotErrorKind::ExpiryOverflow, "$.retention_days");
        let days = days.as_str().parse::<i64>().map_err(|_| fail())?;
        if days <= 0 {
            return Err(SnapshotError::new(
                SnapshotErrorKind::Retention,
                "$.retention_days",
            ));
        }
        let ordinal = days
            .checked_mul(DAY_MICROS)
            .and_then(|d| self.civil.ordinal_microseconds().checked_add(d))
            .ok_or_else(fail)?;
        Ok(Self {
            civil: civil_from_microseconds(ordinal).ok_or_else(fail)?,
            offset: self.offset,
            zone: self.zone.clone(),
        })
    }
}
impl fmt::Debug for SnapshotTime {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        fmt::Display::fmt(self, f)
    }
}
impl fmt::Display for SnapshotTime {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        let civil = self.civil.to_string();
        write!(
            f,
            "{}{}",
            civil.strip_suffix("+00:00").expect("UTC civil carrier"),
            self.zone
        )
    }
}
impl FromStr for SnapshotTime {
    type Err = SnapshotError;
    fn from_str(text: &str) -> SnapshotResult<Self> {
        let fail = || SnapshotError::new(SnapshotErrorKind::Clock, "$.clock.now");
        let text = canonical_datetime(text).ok_or_else(fail)?;
        let at = text
            .get(11..)
            .and_then(|s| s.find(['+', '-']))
            .map(|n| n + 11)
            .ok_or_else(fail)?;
        let civil = format!("{}+00:00", &text[..at])
            .parse::<UtcInstant>()
            .map_err(|_| fail())?;
        let zone = &text[at..];
        let parts = zone[1..].split(':').collect::<Vec<_>>();
        let (whole, fraction) = parts
            .get(2)
            .copied()
            .unwrap_or("0")
            .split_once('.')
            .unwrap_or((parts.get(2).copied().unwrap_or("0"), "0"));
        let number = |s: &str| s.parse::<i64>().map_err(|_| fail());
        let offset = ((number(parts[0])? * 60 + number(parts[1])?) * 60 + number(whole)?)
            * 1_000_000
            + number(fraction)?;
        Ok(Self {
            civil,
            offset: if zone.starts_with('-') {
                -offset
            } else {
                offset
            },
            zone: zone.into(),
        })
    }
}
/// Injected trusted host clock. No ambient wall clock is read by the store.
/// Returned timestamps have a real fixed offset; named-zone/DST policy belongs
/// to an explicitly supplied clock adapter, not an inferred timezone database.
pub trait SnapshotClock: Send + Sync {
    fn now(&self) -> SnapshotResult<SnapshotTime>;
    fn expires_at(&self, now: &SnapshotTime, days: &Integer) -> SnapshotResult<SnapshotTime> {
        now.checked_add_days(days)
    }
}
impl SnapshotClock for SnapshotTime {
    fn now(&self) -> SnapshotResult<SnapshotTime> {
        Ok(self.clone())
    }
}

fn civil_from_microseconds(us: i64) -> Option<UtcInstant> {
    if !(0..=UtcInstant::MAX_ORDINAL_MICROSECONDS).contains(&us) {
        return None;
    }
    let start = |year, month| {
        UtcInstant::new(year, month, 1, 0, 0, 0, 0)
            .expect("valid calendar search bound")
            .ordinal_microseconds()
    };
    let (mut low, mut high) = (1u16, 10_000u16);
    while low + 1 < high {
        let mid = low + (high - low) / 2;
        if start(mid, 1) <= us {
            low = mid;
        } else {
            high = mid;
        }
    }
    let mut month = 1;
    while month < 12 && start(low, month + 1) <= us {
        month += 1;
    }
    let day = ((us - start(low, month)) / DAY_MICROS + 1) as u8;
    let time = us % DAY_MICROS;
    UtcInstant::new(
        low,
        month,
        day,
        (time / 3_600_000_000) as u8,
        ((time / 60_000_000) % 60) as u8,
        ((time / 1_000_000) % 60) as u8,
        (time % 1_000_000) as u32,
    )
    .ok()
}

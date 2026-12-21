//! The hot path of Provero's check in Rust, for measurement only. It reads a compact estimate and
//! KS-2 acts, links each line by its rate code or by the estimate position it cites, converts units,
//! checks arithmetic, price and the cumulative volume, and prints the findings, the sums and the best
//! time of N runs, files read before the clock starts.
//!
//! Scope: the compact XML of reliability_lab/scale.py (attributes only), without grades, storno, VAT,
//! sections or the Minstroy schema. A fraction of the rules on a real XML parser and exact decimals:
//! an upper bound of what a native core could gain. Usage: provero-rust-probe RUNS ESTIMATE ACT...

use quick_xml::events::{BytesStart, Event};
use quick_xml::reader::Reader;
use rust_decimal::Decimal;
use rust_decimal::RoundingStrategy::MidpointNearestEven;
use std::borrow::Cow;
use std::collections::HashMap;
use std::str::FromStr;
use std::time::Instant;

struct Item {
    code: String,
    unit: String,
    qty: Decimal,
    price: Decimal,
    position: String,
}

struct Line {
    code: String,
    unit: String,
    qty: Decimal,
    price: Decimal,
    total: Decimal,
    position: String,
}

/// First non-blank value per field, in document order, attribute names matched without case.
/// Values borrow the document when they hold no escapes: no copy per attribute.
fn fields<'a>(e: &'a BytesStart<'_>, map: &[(&str, usize)], n: usize) -> Vec<Option<Cow<'a, str>>> {
    let mut out: Vec<Option<Cow<'a, str>>> = vec![None; n];
    for a in e.attributes().with_checks(true) {
        let a = a.expect("attribute");
        let key = a.key.as_ref();
        if let Some(&(_, slot)) = map.iter().find(|(k, _)| k.as_bytes().eq_ignore_ascii_case(key)) {
            if out[slot].is_none() {
                let v = match a.value {
                    Cow::Borrowed(b) if !b.contains(&b'&') => Cow::Borrowed(std::str::from_utf8(b).expect("utf8")),
                    _ => Cow::Owned(a.unescape_value().expect("value").into_owned()),
                };
                let trimmed = match v {
                    Cow::Borrowed(b) => Cow::Borrowed(b.trim()),
                    Cow::Owned(o) => Cow::Owned(o.trim().to_string()),
                };
                if !trimmed.is_empty() {
                    out[slot] = Some(trimmed);
                }
            }
        }
    }
    out
}

fn dec(raw: &Option<Cow<str>>) -> Decimal {
    let s = raw.as_deref().expect("missing decimal");
    let d = if s.contains(['\u{a0}', ' ', ',']) {
        Decimal::from_str(&s.replace('\u{a0}', "").replace(' ', "").replace(',', "."))
    } else {
        Decimal::from_str(s)
    }
    .expect("decimal");
    assert!(d.abs() < Decimal::from(10_000_000_000_000i64), "out of range");
    d
}

fn code_key(code: &str) -> String {
    code.split_whitespace().collect::<String>().to_uppercase().replace('Ё', "Е")
}

fn is_local(name: &[u8], want: &str) -> bool {
    let local = name.rsplit(|b| *b == b':').next().unwrap_or(name);
    local.eq_ignore_ascii_case(want.as_bytes())
}

/// (dimension, scale to base) for the units of the scale packages, with a numeric prefix.
fn parse_unit(raw: &str) -> Option<(&'static str, Decimal)> {
    let cleaned = raw.trim().to_lowercase().replace('³', "3").replace('²', "2");
    let (mult, token) = match cleaned.split_once(' ') {
        Some((num, rest)) if num.chars().all(|c| c.is_ascii_digit() || c == '.' || c == ',') => {
            (Decimal::from_str(&num.replace(',', ".")).ok()?, rest.trim().to_string())
        }
        _ => (Decimal::ONE, cleaned.clone()),
    };
    if mult <= Decimal::ZERO {
        return None;
    }
    let (dim, base) = match token.as_str() {
        "м3" | "m3" | "куб.м" => ("V", Decimal::ONE),
        "м2" | "m2" | "кв.м" => ("A", Decimal::ONE),
        "т" | "тн" | "t" => ("M", Decimal::ONE),
        "кг" | "kg" => ("M", Decimal::new(1, 3)),
        "шт" | "шт." | "pcs" => ("P", Decimal::ONE),
        "м" | "m" => ("L", Decimal::ONE),
        _ => return None,
    };
    Some((dim, mult * base))
}

/// The sizes of an act's unit and of the estimate's in base units, when both measure the same.
fn sizes(billed: &str, approved: &str) -> Option<(Decimal, Decimal)> {
    let (a, x) = parse_unit(billed)?;
    let (b, y) = parse_unit(approved)?;
    if a != b {
        return None;
    }
    Some((x, y))
}

fn kopecks(rub: Decimal) -> Decimal {
    rub.round_dp_with_strategy(2, MidpointNearestEven)
}

fn parse_estimate(xml: &str) -> HashMap<String, Item> {
    assert!(!xml.to_uppercase().contains("<!DOCTYPE"), "doctype");
    const MAP: [(&str, usize); 9] = [
        ("code", 0), ("justification", 0), ("cipher", 0), ("unit", 1), ("units", 1),
        ("qty", 2), ("quantity", 2), ("unitprice", 3), ("number", 4),
    ];
    let mut reader = Reader::from_str(xml);
    let mut items = HashMap::new();
    loop {
        match reader.read_event().expect("xml") {
            Event::Empty(e) | Event::Start(e) if is_local(e.name().as_ref(), "item") => {
                let f = fields(&e, &MAP, 5);
                let code = f[0].as_deref().expect("code").to_string();
                let item = Item {
                    code: code.clone(),
                    unit: f[1].as_deref().unwrap_or_default().to_string(),
                    qty: dec(&f[2]),
                    price: dec(&f[3]).round_dp_with_strategy(2, MidpointNearestEven),
                    position: f[4].as_deref().unwrap_or_default().to_string(),
                };
                assert!(items.insert(code, item).is_none(), "duplicate code");
            }
            Event::Eof => break,
            _ => {}
        }
    }
    items
}

fn parse_act(xml: &str) -> Vec<Line> {
    assert!(!xml.to_uppercase().contains("<!DOCTYPE"), "doctype");
    const MAP: [(&str, usize); 12] = [
        ("code", 0), ("justification", 0), ("unit", 1), ("units", 1), ("qty", 2), ("quantity", 2),
        ("unitprice", 3), ("price", 3), ("total", 4), ("sum", 4), ("estimateposition", 5), ("position", 5),
    ];
    let mut reader = Reader::from_str(xml);
    let mut lines = Vec::new();
    loop {
        match reader.read_event().expect("xml") {
            Event::Empty(e) | Event::Start(e) if is_local(e.name().as_ref(), "line") => {
                let f = fields(&e, &MAP, 6);
                lines.push(Line {
                    code: f[0].as_deref().unwrap_or_default().to_string(),
                    unit: f[1].as_deref().unwrap_or_default().to_string(),
                    qty: dec(&f[2]),
                    price: dec(&f[3]),
                    total: dec(&f[4]),
                    position: f[5].as_deref().unwrap_or_default().to_string(),
                });
            }
            Event::Eof => break,
            _ => {}
        }
    }
    lines
}

#[derive(Default, Debug)]
struct Outcome {
    findings: HashMap<&'static str, usize>,
    overpayment: Decimal,
    claimed: Decimal,
}

impl Outcome {
    /// A rule's money is the step from what the line asks for so far down to what it is still owed.
    fn step(&mut self, finding: &'static str, asked: &mut Decimal, owed: Decimal) {
        let rub = (*asked - owed).max(Decimal::ZERO);
        *asked -= rub;
        self.overpayment += rub;
        *self.findings.entry(finding).or_default() += 1;
    }
}

fn audit(estimate_xml: &str, acts_xml: &[String]) -> Outcome {
    let est = parse_estimate(estimate_xml);
    let mut by_code: HashMap<String, Vec<&Item>> = HashMap::new();
    let mut by_position: HashMap<&str, Vec<&Item>> = HashMap::new();
    for item in est.values() {
        by_code.entry(code_key(&item.code)).or_default().push(item);
        by_position.entry(item.position.as_str()).or_default().push(item);
    }
    let mut billed: HashMap<&str, Decimal> = HashMap::new(); // in base units, as the core counts
    let mut known: HashMap<(String, String), Option<(Decimal, Decimal)>> = HashMap::new();
    let mut out = Outcome::default();
    let tol = Decimal::new(2, 2);
    let cent = Decimal::new(1, 2);
    for xml in acts_xml {
        for line in parse_act(xml) {
            out.claimed += line.total;
            let mut asked = line.total;
            let expected = kopecks(line.qty * line.price);
            let reference = est.get(&line.code).or_else(|| {
                let m = by_code.get(&code_key(&line.code))?;
                if m.len() == 1 { Some(m[0]) } else { None }
            }).or_else(|| {
                if line.code.trim_matches(|c| c == ' ' || c == '-' || c == '–' || c == '—').is_empty() {
                    let m = by_position.get(line.position.as_str())?;
                    if m.len() == 1 { Some(m[0]) } else { None }
                } else {
                    None
                }
            });
            let Some(r) = reference else {
                out.step("UNKNOWN_CODE", &mut asked, Decimal::ZERO);
                continue;
            };
            if (line.total - expected).abs() > tol {
                out.step("ARITHMETIC_MISMATCH", &mut asked, expected);
            }
            let both = *known
                .entry((line.unit.clone(), r.unit.clone()))
                .or_insert_with(|| sizes(&line.unit, &r.unit));
            let Some((size, approved_size)) = both else {
                out.step("UNIT_MISMATCH", &mut asked, Decimal::ZERO);
                continue;
            };
            let volume = line.qty * size;
            let (mut allowed, mut allowed_size) = (line.price, size);
            let above = line.price * approved_size - r.price * size;
            if above > cent * (size + approved_size) && volume * above > tol * size * approved_size {
                (allowed, allowed_size) = (r.price, approved_size);
                out.step("PRICE_OVERCHARGE", &mut asked, kopecks(volume * allowed / allowed_size));
            }
            let total = billed.entry(r.code.as_str()).or_insert(Decimal::ZERO);
            let (before, limit) = (*total, r.qty * approved_size);
            *total += volume;
            if *total > limit {
                let within = volume - (*total - before.max(limit));
                out.step("DOUBLE_BILLING", &mut asked, kopecks(within * allowed / allowed_size));
            }
        }
    }
    out
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    let repeats: usize = args[1].parse().expect("repeats");
    let estimate = std::fs::read_to_string(&args[2]).expect("estimate");
    let acts: Vec<String> = args[3..].iter().map(|p| std::fs::read_to_string(p).expect("act")).collect();
    let mut best = f64::MAX;
    let mut last = Outcome::default();
    for _ in 0..repeats {
        let start = Instant::now();
        last = audit(&estimate, &acts);
        best = best.min(start.elapsed().as_secs_f64());
    }
    let mut kinds: Vec<_> = last.findings.iter().collect();
    kinds.sort();
    println!("{{\"best_ms\": {:.2}, \"findings\": {:?}, \"overpayment\": \"{}\", \"claimed\": \"{}\"}}",
             best * 1000.0, kinds, last.overpayment, last.claimed);
}

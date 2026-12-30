//! validator — spec validator for the Linux Frankenstein builder.
//!
//! Std only, no external crates: hand-written minimal JSON parser and
//! hand-written SHA-256, so it builds offline with a single rustc call.
//!
//! Usage:
//!   validator <spec.json>     print JSON verdict, exit 0 valid / 2 invalid
//!   validator --sha256 <file> print hex SHA-256 of the file
//!
//! Exit codes: 0 = valid, 2 = invalid (including JSON parse errors,
//! which are reported as a verdict with valid:false), 1 = usage/IO error.

use std::collections::{HashMap, HashSet};
use std::env;
use std::fs;
use std::process::exit;

// ---------------------------------------------------------------- JSON value

#[derive(Clone, Debug)]
enum Value {
    Null,
    Bool(bool),
    /// Raw literal plus its f64 value (raw kept for integer checks).
    Number(String, f64),
    Str(String),
    Array(Vec<Value>),
    Object(Vec<(String, Value)>),
}

struct Parser {
    chars: Vec<char>,
    pos: usize,
}

const MAX_DEPTH: usize = 100;

impl Parser {
    fn new(input: &str) -> Parser {
        Parser {
            chars: input.chars().collect(),
            pos: 0,
        }
    }

    fn peek(&self) -> Option<char> {
        self.chars.get(self.pos).copied()
    }

    fn bump(&mut self) -> Option<char> {
        let c = self.peek();
        if c.is_some() {
            self.pos += 1;
        }
        c
    }

    fn skip_ws(&mut self) {
        while matches!(self.peek(), Some(' ' | '\t' | '\n' | '\r')) {
            self.pos += 1;
        }
    }

    fn expect(&mut self, want: char) -> Result<(), String> {
        self.skip_ws();
        match self.bump() {
            Some(c) if c == want => Ok(()),
            other => Err(format!(
                "expected '{}' at position {}, found {:?}",
                want, self.pos, other
            )),
        }
    }

    fn parse(&mut self) -> Result<Value, String> {
        let v = self.parse_value(0)?;
        self.skip_ws();
        if self.pos != self.chars.len() {
            return Err(format!("trailing characters at position {}", self.pos));
        }
        Ok(v)
    }

    fn parse_value(&mut self, depth: usize) -> Result<Value, String> {
        if depth > MAX_DEPTH {
            return Err("nesting too deep".to_string());
        }
        self.skip_ws();
        match self.peek() {
            Some('{') => self.parse_object(depth),
            Some('[') => self.parse_array(depth),
            Some('"') => Ok(Value::Str(self.parse_string()?)),
            Some('t') => self.parse_literal("true", Value::Bool(true)),
            Some('f') => self.parse_literal("false", Value::Bool(false)),
            Some('n') => self.parse_literal("null", Value::Null),
            Some(c) if c == '-' || c.is_ascii_digit() => self.parse_number(),
            other => Err(format!(
                "unexpected character {:?} at position {}",
                other, self.pos
            )),
        }
    }

    fn parse_literal(&mut self, lit: &str, value: Value) -> Result<Value, String> {
        for want in lit.chars() {
            if self.bump() != Some(want) {
                return Err(format!("invalid literal at position {}", self.pos));
            }
        }
        Ok(value)
    }

    fn parse_object(&mut self, depth: usize) -> Result<Value, String> {
        self.expect('{')?;
        let mut entries: Vec<(String, Value)> = Vec::new();
        self.skip_ws();
        if self.peek() == Some('}') {
            self.pos += 1;
            return Ok(Value::Object(entries));
        }
        loop {
            self.skip_ws();
            if self.peek() != Some('"') {
                return Err(format!(
                    "expected object key string at position {}",
                    self.pos
                ));
            }
            let key = self.parse_string()?;
            if entries.iter().any(|(k, _)| *k == key) {
                return Err(format!("duplicate object key {:?}", key));
            }
            self.expect(':')?;
            let value = self.parse_value(depth + 1)?;
            entries.push((key, value));
            self.skip_ws();
            match self.bump() {
                Some(',') => continue,
                Some('}') => break,
                other => {
                    return Err(format!(
                        "expected ',' or '}}' at position {}, found {:?}",
                        self.pos, other
                    ))
                }
            }
        }
        Ok(Value::Object(entries))
    }

    fn parse_array(&mut self, depth: usize) -> Result<Value, String> {
        self.expect('[')?;
        let mut items: Vec<Value> = Vec::new();
        self.skip_ws();
        if self.peek() == Some(']') {
            self.pos += 1;
            return Ok(Value::Array(items));
        }
        loop {
            let value = self.parse_value(depth + 1)?;
            items.push(value);
            self.skip_ws();
            match self.bump() {
                Some(',') => continue,
                Some(']') => break,
                other => {
                    return Err(format!(
                        "expected ',' or ']' at position {}, found {:?}",
                        self.pos, other
                    ))
                }
            }
        }
        Ok(Value::Array(items))
    }

    fn parse_hex4(&mut self) -> Result<u32, String> {
        let mut value: u32 = 0;
        for _ in 0..4 {
            let c = self
                .bump()
                .ok_or_else(|| "truncated \\u escape".to_string())?;
            let digit = c
                .to_digit(16)
                .ok_or_else(|| format!("invalid hex digit {:?} in \\u escape", c))?;
            value = value * 16 + digit;
        }
        Ok(value)
    }

    fn parse_string(&mut self) -> Result<String, String> {
        self.expect('"')?;
        let mut out = String::new();
        loop {
            let c = self
                .bump()
                .ok_or_else(|| "unterminated string".to_string())?;
            match c {
                '"' => break,
                '\\' => {
                    let esc = self
                        .bump()
                        .ok_or_else(|| "unterminated escape".to_string())?;
                    match esc {
                        '"' => out.push('"'),
                        '\\' => out.push('\\'),
                        '/' => out.push('/'),
                        'b' => out.push('\u{0008}'),
                        'f' => out.push('\u{000C}'),
                        'n' => out.push('\n'),
                        'r' => out.push('\r'),
                        't' => out.push('\t'),
                        'u' => {
                            let first = self.parse_hex4()?;
                            if (0xD800..0xDC00).contains(&first) {
                                // High surrogate: a low surrogate must follow.
                                if self.bump() != Some('\\') || self.bump() != Some('u') {
                                    return Err("unpaired high surrogate".to_string());
                                }
                                let second = self.parse_hex4()?;
                                if !(0xDC00..0xE000).contains(&second) {
                                    return Err("invalid low surrogate".to_string());
                                }
                                let cp =
                                    0x10000 + ((first - 0xD800) << 10) + (second - 0xDC00);
                                out.push(
                                    char::from_u32(cp)
                                        .ok_or_else(|| "invalid code point".to_string())?,
                                );
                            } else if (0xDC00..0xE000).contains(&first) {
                                return Err("unpaired low surrogate".to_string());
                            } else {
                                out.push(
                                    char::from_u32(first)
                                        .ok_or_else(|| "invalid code point".to_string())?,
                                );
                            }
                        }
                        other => return Err(format!("invalid escape \\{}", other)),
                    }
                }
                c if (c as u32) < 0x20 => {
                    return Err("unescaped control character in string".to_string())
                }
                c => out.push(c),
            }
        }
        Ok(out)
    }

    fn parse_number(&mut self) -> Result<Value, String> {
        let start = self.pos;
        if self.peek() == Some('-') {
            self.pos += 1;
        }
        // Integer part: 0 | [1-9][0-9]*
        match self.peek() {
            Some('0') => {
                self.pos += 1;
            }
            Some(c) if ('1'..='9').contains(&c) => {
                while matches!(self.peek(), Some(d) if d.is_ascii_digit()) {
                    self.pos += 1;
                }
            }
            _ => return Err(format!("invalid number at position {}", start)),
        }
        // Fraction part.
        if self.peek() == Some('.') {
            self.pos += 1;
            if !matches!(self.peek(), Some(d) if d.is_ascii_digit()) {
                return Err(format!("invalid number fraction at position {}", start));
            }
            while matches!(self.peek(), Some(d) if d.is_ascii_digit()) {
                self.pos += 1;
            }
        }
        // Exponent part.
        if matches!(self.peek(), Some('e' | 'E')) {
            self.pos += 1;
            if matches!(self.peek(), Some('+' | '-')) {
                self.pos += 1;
            }
            if !matches!(self.peek(), Some(d) if d.is_ascii_digit()) {
                return Err(format!("invalid number exponent at position {}", start));
            }
            while matches!(self.peek(), Some(d) if d.is_ascii_digit()) {
                self.pos += 1;
            }
        }
        let raw: String = self.chars[start..self.pos].iter().collect();
        let value: f64 = raw
            .parse()
            .map_err(|_| format!("invalid number {:?}", raw))?;
        if !value.is_finite() {
            return Err(format!("number out of range {:?}", raw));
        }
        Ok(Value::Number(raw, value))
    }
}

// ------------------------------------------------------------------- SHA-256

const SHA256_K: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

fn sha256_hex(data: &[u8]) -> String {
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab,
        0x5be0cd19,
    ];

    // Padding: 0x80, zeros, then 64-bit big-endian bit length.
    let bit_len = (data.len() as u64).wrapping_mul(8);
    let mut msg: Vec<u8> = Vec::with_capacity(data.len() + 72);
    msg.extend_from_slice(data);
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_be_bytes());

    for chunk in msg.chunks_exact(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([
                chunk[i * 4],
                chunk[i * 4 + 1],
                chunk[i * 4 + 2],
                chunk[i * 4 + 3],
            ]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }

        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh) =
            (h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);

        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ ((!e) & g);
            let temp1 = hh
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(SHA256_K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let temp2 = s0.wrapping_add(maj);

            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(temp1);
            d = c;
            c = b;
            b = a;
            a = temp1.wrapping_add(temp2);
        }

        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }

    let mut out = String::with_capacity(64);
    for word in h.iter() {
        out.push_str(&format!("{:08x}", word));
    }
    out
}

// -------------------------------------------------------------- verdict output

fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    for c in s.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out
}

fn print_verdict(errors: &[String], warnings: &[String]) {
    let valid = errors.is_empty();
    let err_json: Vec<String> = errors
        .iter()
        .map(|e| format!("\"{}\"", json_escape(e)))
        .collect();
    let warn_json: Vec<String> = warnings
        .iter()
        .map(|w| format!("\"{}\"", json_escape(w)))
        .collect();
    println!(
        "{{\"valid\":{},\"errors\":[{}],\"warnings\":[{}]}}",
        valid,
        err_json.join(","),
        warn_json.join(",")
    );
}

// --------------------------------------------------------------- validation

fn err(errors: &mut Vec<String>, path: &str, message: &str) {
    errors.push(format!("{}: {}", path, message));
}

fn type_name(v: &Value) -> &'static str {
    match v {
        Value::Null => "null",
        Value::Bool(_) => "boolean",
        Value::Number(_, _) => "number",
        Value::Str(_) => "string",
        Value::Array(_) => "array",
        Value::Object(_) => "object",
    }
}

fn get_field<'a>(obj: &'a [(String, Value)], key: &str) -> Option<&'a Value> {
    obj.iter().find(|(k, _)| k == key).map(|(_, v)| v)
}

/// Fetch a required field; records an error and returns None if missing.
fn required<'a>(
    obj: &'a [(String, Value)],
    key: &str,
    parent_path: &str,
    errors: &mut Vec<String>,
) -> Option<&'a Value> {
    match get_field(obj, key) {
        Some(v) => Some(v),
        None => {
            let path = if parent_path == "$" {
                key.to_string()
            } else {
                format!("{}.{}", parent_path, key)
            };
            err(errors, &path, "missing required field");
            None
        }
    }
}

fn as_object<'a>(
    v: &'a Value,
    path: &str,
    errors: &mut Vec<String>,
) -> Option<&'a Vec<(String, Value)>> {
    match v {
        Value::Object(entries) => Some(entries),
        other => {
            err(
                errors,
                path,
                &format!("must be an object, got {}", type_name(other)),
            );
            None
        }
    }
}

fn as_array<'a>(v: &'a Value, path: &str, errors: &mut Vec<String>) -> Option<&'a Vec<Value>> {
    match v {
        Value::Array(items) => Some(items),
        other => {
            err(
                errors,
                path,
                &format!("must be an array, got {}", type_name(other)),
            );
            None
        }
    }
}

fn as_str<'a>(v: &'a Value, path: &str, errors: &mut Vec<String>) -> Option<&'a str> {
    match v {
        Value::Str(s) => Some(s.as_str()),
        other => {
            err(
                errors,
                path,
                &format!("must be a string, got {}", type_name(other)),
            );
            None
        }
    }
}

fn as_bool(v: &Value, path: &str, errors: &mut Vec<String>) -> Option<bool> {
    match v {
        Value::Bool(b) => Some(*b),
        other => {
            err(
                errors,
                path,
                &format!("must be a boolean, got {}", type_name(other)),
            );
            None
        }
    }
}

/// Integer-valued number within i64 range.
fn as_int(v: &Value, path: &str, errors: &mut Vec<String>) -> Option<i64> {
    match v {
        Value::Number(_, n) => {
            if n.fract() == 0.0 && *n >= -9.223_372_036_854_776e18 && *n <= 9.223_372_036_854_776e18
            {
                Some(*n as i64)
            } else {
                err(errors, path, "must be an integer");
                None
            }
        }
        other => {
            err(
                errors,
                path,
                &format!("must be an integer, got {}", type_name(other)),
            );
            None
        }
    }
}

fn check_int_range(
    obj: &[(String, Value)],
    key: &str,
    parent_path: &str,
    min: i64,
    max: i64,
    errors: &mut Vec<String>,
) -> Option<i64> {
    let path = format!("{}.{}", parent_path, key);
    let value = required(obj, key, parent_path, errors)?;
    let n = as_int(value, &path, errors)?;
    if n < min || n > max {
        err(
            errors,
            &path,
            &format!("must be between {} and {}, got {}", min, max, n),
        );
        return None;
    }
    Some(n)
}

/// Non-empty (after trimming), <= 200 chars, no control characters.
fn check_short_text(s: &str, path: &str, errors: &mut Vec<String>) {
    if s.trim().is_empty() {
        err(errors, path, "must not be empty");
    }
    if s.chars().count() > 200 {
        err(errors, path, "must be at most 200 characters");
    }
    if s.chars().any(|c| c.is_control()) {
        err(errors, path, "must not contain control characters");
    }
}

/// Regex equivalent of ^[a-z0-9][a-z0-9._+-]*$
fn is_valid_name(s: &str) -> bool {
    let mut chars = s.chars();
    match chars.next() {
        Some(c) if c.is_ascii_lowercase() || c.is_ascii_digit() => {}
        _ => return false,
    }
    chars.all(|c| {
        c.is_ascii_lowercase() || c.is_ascii_digit() || matches!(c, '.' | '_' | '+' | '-')
    })
}

fn check_name(s: &str, path: &str, errors: &mut Vec<String>) {
    if !is_valid_name(s) {
        err(
            errors,
            path,
            &format!(
                "invalid name {:?}, must match ^[a-z0-9][a-z0-9._+-]*$",
                s
            ),
        );
    }
}

/// services / packages: array of valid names, no duplicates.
fn check_name_list(
    obj: &[(String, Value)],
    key: &str,
    errors: &mut Vec<String>,
) {
    let value = match required(obj, key, "$", errors) {
        Some(v) => v,
        None => return,
    };
    let items = match as_array(value, key, errors) {
        Some(items) => items,
        None => return,
    };
    let mut seen: HashSet<&str> = HashSet::new();
    for (i, item) in items.iter().enumerate() {
        let path = format!("{}[{}]", key, i);
        if let Some(name) = as_str(item, &path, errors) {
            check_name(name, &path, errors);
            if !seen.insert(name) {
                err(errors, &path, &format!("duplicate name {:?}", name));
            }
        }
    }
}

const ARCH_ALLOWLIST: [&str; 3] = ["x86_64", "aarch64", "armv7"];
const LICENSE_ALLOWLIST: [&str; 8] = [
    "GPL-2.0",
    "GPL-3.0",
    "LGPL-2.1",
    "MIT",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "MPL-2.0",
];
const TOP_LEVEL_FIELDS: [&str; 9] = [
    "schema_version",
    "device",
    "goal",
    "base",
    "modules",
    "services",
    "packages",
    "limits",
    "risk",
];

fn validate(root: &Value) -> Vec<String> {
    let mut errors: Vec<String> = Vec::new();

    let top = match as_object(root, "$", &mut errors) {
        Some(obj) => obj,
        None => return errors,
    };

    for (key, _) in top.iter() {
        if !TOP_LEVEL_FIELDS.contains(&key.as_str()) {
            err(&mut errors, key, "unknown top-level field");
        }
    }

    // schema_version == 1
    if let Some(v) = required(top, "schema_version", "$", &mut errors) {
        if let Some(n) = as_int(v, "schema_version", &mut errors) {
            if n != 1 {
                err(
                    &mut errors,
                    "schema_version",
                    &format!("must be 1, got {}", n),
                );
            }
        }
    }

    // device
    let mut storage_mb: Option<i64> = None;
    if let Some(v) = required(top, "device", "$", &mut errors) {
        if let Some(device) = as_object(v, "device", &mut errors) {
            if let Some(name_v) = required(device, "name", "device", &mut errors) {
                if let Some(name) = as_str(name_v, "device.name", &mut errors) {
                    check_short_text(name, "device.name", &mut errors);
                }
            }
            if let Some(arch_v) = required(device, "arch", "device", &mut errors) {
                if let Some(arch) = as_str(arch_v, "device.arch", &mut errors) {
                    if !ARCH_ALLOWLIST.contains(&arch) {
                        err(
                            &mut errors,
                            "device.arch",
                            &format!(
                                "must be one of {}, got {:?}",
                                ARCH_ALLOWLIST.join(", "),
                                arch
                            ),
                        );
                    }
                }
            }
            check_int_range(device, "ram_mb", "device", 128, 65536, &mut errors);
            storage_mb =
                check_int_range(device, "storage_mb", "device", 256, 1048576, &mut errors);
        }
    }

    // goal
    if let Some(v) = required(top, "goal", "$", &mut errors) {
        if let Some(goal) = as_object(v, "goal", &mut errors) {
            if let Some(summary_v) = required(goal, "summary", "goal", &mut errors) {
                if let Some(summary) = as_str(summary_v, "goal.summary", &mut errors) {
                    check_short_text(summary, "goal.summary", &mut errors);
                }
            }
            if let Some(prio_v) = required(goal, "priorities", "goal", &mut errors) {
                if let Some(items) = as_array(prio_v, "goal.priorities", &mut errors) {
                    if items.is_empty() {
                        err(
                            &mut errors,
                            "goal.priorities",
                            "must be a non-empty list",
                        );
                    }
                    for (i, item) in items.iter().enumerate() {
                        let path = format!("goal.priorities[{}]", i);
                        if let Some(s) = as_str(item, &path, &mut errors) {
                            if s.trim().is_empty() {
                                err(&mut errors, &path, "must not be empty");
                            }
                            if s.chars().any(|c| c.is_control()) {
                                err(
                                    &mut errors,
                                    &path,
                                    "must not contain control characters",
                                );
                            }
                        }
                    }
                }
            }
        }
    }

    // base
    if let Some(v) = required(top, "base", "$", &mut errors) {
        if let Some(base) = as_object(v, "base", &mut errors) {
            if let Some(name_v) = required(base, "name", "base", &mut errors) {
                if let Some(name) = as_str(name_v, "base.name", &mut errors) {
                    check_short_text(name, "base.name", &mut errors);
                }
            }
            if let Some(url_v) = required(base, "source_url", "base", &mut errors) {
                if let Some(url) = as_str(url_v, "base.source_url", &mut errors) {
                    if !url.starts_with("https://") || url.len() <= "https://".len() {
                        err(
                            &mut errors,
                            "base.source_url",
                            "must start with https:// followed by a host",
                        );
                    }
                    if url.chars().any(|c| {
                        c.is_whitespace()
                            || c.is_control()
                            || matches!(c, ';' | '&' | '|' | '$' | '`')
                    }) {
                        err(
                            &mut errors,
                            "base.source_url",
                            "must not contain whitespace, control characters or shell metacharacters (; & | $ `)",
                        );
                    }
                }
            }
            if let Some(lic_v) = required(base, "license", "base", &mut errors) {
                if let Some(license) = as_str(lic_v, "base.license", &mut errors) {
                    if !LICENSE_ALLOWLIST.contains(&license) {
                        err(
                            &mut errors,
                            "base.license",
                            &format!(
                                "must be one of {}, got {:?}",
                                LICENSE_ALLOWLIST.join(", "),
                                license
                            ),
                        );
                    }
                }
            }
        }
    }

    // modules
    if let Some(v) = required(top, "modules", "$", &mut errors) {
        if let Some(items) = as_array(v, "modules", &mut errors) {
            let mut seen_pairs: HashSet<String> = HashSet::new();
            let mut actions_by_name: HashMap<String, HashSet<String>> = HashMap::new();
            for (i, item) in items.iter().enumerate() {
                let path = format!("modules[{}]", i);
                let module = match as_object(item, &path, &mut errors) {
                    Some(m) => m,
                    None => continue,
                };
                let mut name_ok: Option<&str> = None;
                if let Some(name_v) = required(module, "name", &path, &mut errors) {
                    let name_path = format!("{}.name", path);
                    if let Some(name) = as_str(name_v, &name_path, &mut errors) {
                        check_name(name, &name_path, &mut errors);
                        name_ok = Some(name);
                    }
                }
                let mut action_ok: Option<&str> = None;
                if let Some(action_v) = required(module, "action", &path, &mut errors) {
                    let action_path = format!("{}.action", path);
                    if let Some(action) = as_str(action_v, &action_path, &mut errors) {
                        if action == "include" || action == "exclude" {
                            action_ok = Some(action);
                        } else {
                            err(
                                &mut errors,
                                &action_path,
                                &format!(
                                    "must be \"include\" or \"exclude\", got {:?}",
                                    action
                                ),
                            );
                        }
                    }
                }
                if let Some(reason_v) = required(module, "reason", &path, &mut errors) {
                    let reason_path = format!("{}.reason", path);
                    if let Some(reason) = as_str(reason_v, &reason_path, &mut errors) {
                        if reason.chars().any(|c| c.is_control()) {
                            err(
                                &mut errors,
                                &reason_path,
                                "must not contain control characters",
                            );
                        }
                    }
                }
                if let (Some(name), Some(action)) = (name_ok, action_ok) {
                    let pair = format!("{}\u{0}{}", name, action);
                    if !seen_pairs.insert(pair) {
                        err(
                            &mut errors,
                            &path,
                            &format!("duplicate module {:?} with action {:?}", name, action),
                        );
                    }
                    actions_by_name
                        .entry(name.to_string())
                        .or_default()
                        .insert(action.to_string());
                }
            }
            let mut conflicted: Vec<&String> = actions_by_name
                .iter()
                .filter(|(_, actions)| actions.len() > 1)
                .map(|(name, _)| name)
                .collect();
            conflicted.sort();
            for name in conflicted {
                err(
                    &mut errors,
                    "modules",
                    &format!(
                        "module {:?} is both include and exclude",
                        name
                    ),
                );
            }
        }
    }

    // services / packages
    check_name_list(top, "services", &mut errors);
    check_name_list(top, "packages", &mut errors);

    // limits
    if let Some(v) = required(top, "limits", "$", &mut errors) {
        if let Some(limits) = as_object(v, "limits", &mut errors) {
            if let Some(image_v) = required(limits, "image_max_mb", "limits", &mut errors) {
                if let Some(image_max) = as_int(image_v, "limits.image_max_mb", &mut errors) {
                    if image_max <= 0 {
                        err(
                            &mut errors,
                            "limits.image_max_mb",
                            &format!("must be > 0, got {}", image_max),
                        );
                    } else if let Some(storage) = storage_mb {
                        if image_max > storage {
                            err(
                                &mut errors,
                                "limits.image_max_mb",
                                &format!(
                                    "must be <= device.storage_mb ({}), got {}",
                                    storage, image_max
                                ),
                            );
                        }
                    }
                }
            }
            check_int_range(
                limits,
                "build_timeout_s",
                "limits",
                10,
                7200,
                &mut errors,
            );
        }
    }

    // risk
    if let Some(v) = required(top, "risk", "$", &mut errors) {
        if let Some(risk) = as_object(v, "risk", &mut errors) {
            let mut brick_ack: Option<bool> = None;
            if let Some(brick_v) = required(risk, "brick_acknowledged", "risk", &mut errors) {
                brick_ack = as_bool(brick_v, "risk.brick_acknowledged", &mut errors);
            }
            if let Some(target_v) = required(risk, "write_target", "risk", &mut errors) {
                if let Some(target) = as_str(target_v, "risk.write_target", &mut errors) {
                    if target != "none" && target != "usb-user-selected" {
                        err(
                            &mut errors,
                            "risk.write_target",
                            &format!(
                                "must be \"none\" or \"usb-user-selected\", got {:?}",
                                target
                            ),
                        );
                    } else if target != "none" && brick_ack != Some(true) {
                        err(
                            &mut errors,
                            "risk.brick_acknowledged",
                            "must be true when risk.write_target is not \"none\"",
                        );
                    }
                }
            }
        }
    }

    errors
}

// ---------------------------------------------------------------------- main

fn main() {
    let args: Vec<String> = env::args().collect();

    // validator --sha256 <file>
    if args.len() == 3 && args[1] == "--sha256" {
        match fs::read(&args[2]) {
            Ok(data) => {
                println!("{}", sha256_hex(&data));
                exit(0);
            }
            Err(e) => {
                eprintln!("validator: cannot read {}: {}", args[2], e);
                exit(1);
            }
        }
    }

    // validator <spec.json>
    if args.len() != 2 || args[1].starts_with("--") {
        print_verdict(
            &["$: usage: validator <spec.json> | validator --sha256 <file>".to_string()],
            &[],
        );
        exit(1);
    }

    let content = match fs::read_to_string(&args[1]) {
        Ok(c) => c,
        Err(e) => {
            print_verdict(
                &[format!("$: cannot read {}: {}", args[1], e)],
                &[],
            );
            exit(1);
        }
    };

    let mut parser = Parser::new(&content);
    let root = match parser.parse() {
        Ok(v) => v,
        Err(e) => {
            // Parse error = invalid spec: verdict with valid:false, exit 2.
            print_verdict(&[format!("$: invalid JSON: {}", e)], &[]);
            exit(2);
        }
    };

    let errors = validate(&root);
    let valid = errors.is_empty();
    print_verdict(&errors, &[]);
    exit(if valid { 0 } else { 2 });
}

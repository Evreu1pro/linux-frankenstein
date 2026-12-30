#!/bin/sh
# Build the validator and check exit codes + SHA-256 known vectors.
# Build route: cargo build --release if cargo exists, else rustc -O.
# If neither exists: fail honestly, install nothing.
set -u

TESTS_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
VALIDATOR_DIR=$(dirname -- "$TESTS_DIR")
cd "$VALIDATOR_DIR" || exit 1

BIN=""
if command -v cargo >/dev/null 2>&1; then
    echo "== building with cargo =="
    if ! cargo build --release; then
        echo "FAIL: cargo build --release failed" >&2
        exit 1
    fi
    BIN="$VALIDATOR_DIR/target/release/validator"
elif command -v rustc >/dev/null 2>&1; then
    echo "== cargo not found, building with rustc =="
    mkdir -p "$TESTS_DIR/.bin"
    BIN="$TESTS_DIR/.bin/validator"
    if ! rustc -O src/main.rs -o "$BIN"; then
        echo "FAIL: rustc build failed" >&2
        exit 1
    fi
else
    echo "FAIL: neither cargo nor rustc found in PATH; cannot build validator." >&2
    echo "Install a Rust toolchain and re-run: sh tests/run_tests.sh" >&2
    exit 1
fi

if [ ! -x "$BIN" ]; then
    echo "FAIL: built binary not found/executable: $BIN" >&2
    exit 1
fi

FAILURES=0

check() {
    # check <description> <expected-exit> <command...>
    desc=$1
    want=$2
    shift 2
    out=$("$@" 2>&1)
    got=$?
    if [ "$got" -eq "$want" ]; then
        echo "ok   $desc (exit $got)"
    else
        echo "FAIL $desc: expected exit $want, got $got; output: $out" >&2
        FAILURES=$((FAILURES + 1))
    fi
    LAST_OUT=$out
}

# valid spec -> exit 0, valid:true
check "valid.json" 0 "$BIN" "$TESTS_DIR/valid.json"
case "$LAST_OUT" in
    *'"valid":true'*) echo "ok   valid.json verdict valid:true" ;;
    *) echo "FAIL valid.json verdict: $LAST_OUT" >&2; FAILURES=$((FAILURES + 1)) ;;
esac

# every invalid-*.json -> exit 2, valid:false
found_invalid=0
for f in "$TESTS_DIR"/invalid-*.json; do
    [ -e "$f" ] || continue
    found_invalid=$((found_invalid + 1))
    check "$(basename "$f")" 2 "$BIN" "$f"
    case "$LAST_OUT" in
        *'"valid":false'*) : ;;
        *) echo "FAIL $(basename "$f") verdict: $LAST_OUT" >&2; FAILURES=$((FAILURES + 1)) ;;
    esac
done
if [ "$found_invalid" -lt 6 ]; then
    echo "FAIL: expected at least 6 invalid-*.json fixtures, found $found_invalid" >&2
    FAILURES=$((FAILURES + 1))
fi

# usage / IO errors -> exit 1
check "no arguments" 1 "$BIN"
check "missing file" 1 "$BIN" "$TESTS_DIR/does-not-exist.json"
check "sha256 missing file" 1 "$BIN" --sha256 "$TESTS_DIR/does-not-exist.bin"

# malformed JSON -> verdict valid:false, exit 2
TMPDIR_WORK=$(mktemp -d)
trap 'rm -rf "$TMPDIR_WORK"' EXIT INT TERM
printf '{not json' > "$TMPDIR_WORK/broken.json"
check "malformed JSON" 2 "$BIN" "$TMPDIR_WORK/broken.json"

# SHA-256 known vectors (FIPS 180-4 examples)
printf 'abc' > "$TMPDIR_WORK/abc.bin"
check "sha256 of 'abc'" 0 "$BIN" --sha256 "$TMPDIR_WORK/abc.bin"
if [ "$LAST_OUT" = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad" ]; then
    echo "ok   sha256('abc') vector matches"
else
    echo "FAIL sha256('abc'): got $LAST_OUT" >&2
    FAILURES=$((FAILURES + 1))
fi

printf '' > "$TMPDIR_WORK/empty.bin"
check "sha256 of empty input" 0 "$BIN" --sha256 "$TMPDIR_WORK/empty.bin"
if [ "$LAST_OUT" = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855" ]; then
    echo "ok   sha256('') vector matches"
else
    echo "FAIL sha256(''): got $LAST_OUT" >&2
    FAILURES=$((FAILURES + 1))
fi

if [ "$FAILURES" -ne 0 ]; then
    echo "FAILED: $FAILURES check(s) failed" >&2
    exit 1
fi
echo "ALL TESTS PASSED"
exit 0

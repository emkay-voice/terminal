#!/bin/sh
# Emkay Terminal: do scripts work? Each line says ✓ or ✗, and the end how many.
#   wget https://raw.githubusercontent.com/emkay-voice/terminal/main/examples/selftest.sh
#   sh selftest.sh

ok=0
bad=0
check() {
  if [ "$2" = "$3" ]; then
    echo "✓ $1"
    ok=$((ok + 1))
  else
    echo "✗ $1 – wanted '$3', got '$2'"
    bad=$((bad + 1))
  fi
}

# variables and arithmetic
x=5
check "variable" "$x" "5"
check "arithmetic" "$(( (x + 3) * 2 ))" "16"

# if / elif / else
if [ $x -gt 10 ]; then r=big; elif [ $x -gt 3 ]; then r=middle; else r=small; fi
check "if/elif/else" "$r" "middle"

# for over words, $( … ) and seq
s=""
for i in $(seq 1 4); do s="$s$i"; done
check "for + seq" "$s" "1234"

# while and until
n=0
while [ $n -lt 3 ]; do n=$((n + 1)); done
check "while" "$n" "3"
until [ $n -eq 0 ]; do n=$((n - 1)); done
check "until" "$n" "0"

# break and continue
s=""
for i in 1 2 3 4 5; do
  [ $i = 2 ] && continue
  [ $i = 4 ] && break
  s="$s$i"
done
check "break/continue" "$s" "13"

# case
word=hello
case $word in
  h*) r=starts-with-h ;;
  *) r=other ;;
esac
check "case" "$r" "starts-with-h"

# functions, arguments and return
add() { echo $(( $1 + $2 )); }
check "function" "$(add 20 22)" "42"
is_even() { [ $(( $1 % 2 )) -eq 0 ]; return; }
is_even 4 && r=even || r=odd
check "return status" "$r" "even"

# && and ||
false || r=or
check "||" "$r" "or"
true && false || r=fallback
check "&& ||" "$r" "fallback"

# test
touch /tmp/selftest-file
[ -f /tmp/selftest-file ] && r=file || r=none
check "test -f" "$r" "file"
rm /tmp/selftest-file
[ -z "" ] && r=empty || r=not
check "test -z" "$r" "empty"

# text
check "printf" "$(printf '%s-%d' a 7)" "a-7"
check "basename" "$(basename /opt/emkay/x.py .py)" "x"
check "dirname" "$(dirname /opt/emkay/x.py)" "/opt/emkay"
check "expr" "$(expr 6 \* 7)" "42"
echo "one two" | read first second
check "read" "$first/$second" "one/two"

# the system
check "uname" "$(uname -n)" "$(hostname)"

echo
echo "$ok passed, $bad failed"
[ $bad -eq 0 ]

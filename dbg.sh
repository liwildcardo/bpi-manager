#!/bin/ash
f=/tmp/sc_phy0-ap0.txt
echo "empty_lines=$(grep -c '^$' "$f")"
echo "bss=$(grep -c '^BSS' "$f")"
awk -f /tmp/scan.awk "$f" | wc -l
awk 'BEGIN{print "awk-ok"}'
head -c 200 "$f" | cat -A | head -5

#!/usr/bin/env bash
# Uruchamia test w trybie bez GUI i generuje raport HTML + zestawienie SLA.
#   ./run.sh <smoke|light|normal|peak|spike> [dodatkowe -J...]
# Przykład: ./run.sh smoke -Jhost=moj-osticket.azurewebsites.net
set -euo pipefail
PROFILE=${1:?Użycie: ./run.sh <smoke|light|normal|peak|spike> [-Jklucz=wartość ...]}; shift
DIR=$(cd "$(dirname "$0")" && pwd)
[ -f "$DIR/config/$PROFILE.properties" ] || { echo "Brak profilu config/$PROFILE.properties"; exit 2; }
JMETER=${JMETER:-$(command -v jmeter || echo "$HOME/tools/apache-jmeter/bin/jmeter")}

if grep -q '^host=CHANGE-ME' "$DIR/config/target.properties" && [[ " $* " != *" -Jhost="* ]]; then
  echo "Uzupełnij host w config/target.properties albo podaj -Jhost=..."; exit 2
fi

case "$PROFILE" in
  peak|spike) export HEAP=${HEAP:-"-Xms4g -Xmx10g -XX:MaxMetaspaceSize=512m"} ;;
  *)          export HEAP=${HEAP:-"-Xms1g -Xmx2g"} ;;
esac

OUT="$DIR/results/$PROFILE-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"
echo "Wyniki: $OUT"

"$JMETER" -n -t "$DIR/osticket-load.jmx" \
  -q "$DIR/config/common.properties" -q "$DIR/config/target.properties" -q "$DIR/config/$PROFILE.properties" \
  -Jerrors_file="$OUT/errors.xml" \
  -l "$OUT/results.jtl" -j "$OUT/jmeter.log" -e -o "$OUT/report" "$@"

python3 "$DIR/sla_check.py" "$OUT/results.jtl" ${SLA_ARGS:-} | tee "$OUT/sla.txt" || true
echo "Raport HTML: $OUT/report/index.html"

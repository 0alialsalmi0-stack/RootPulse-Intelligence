#!/usr/bin/env bash
set -uo pipefail

log_file=/tmp/rootpulse-instrumented-tests.log
max_attempts=4

for attempt in $(seq 1 "$max_attempts"); do
  if bash ./gradlew :android:rootpulse:connectedDebugAndroidTest :android:rootpulse-integration:connectedDebugAndroidTest :android:genoua-sandbox:connectedDebugAndroidTest --no-daemon --stacktrace >"$log_file" 2>&1; then
    cat "$log_file"
    exit 0
  else
    result=$?
  fi

  cat "$log_file"

  if ! grep -Eiq 'HTTP 429|Too Many Requests|Received status code 429|Could not GET.*maven' "$log_file"; then
    echo "Instrumentation tests failed for a reason other than Maven Central throttling; not retrying."
    exit "$result"
  fi

  if [ "$attempt" -eq "$max_attempts" ]; then
    echo "Maven Central throttling persisted after four attempts."
    exit 1
  fi

  delay=$((attempt * 20))
  echo "Maven Central returned HTTP 429; retrying in ${delay}s (attempt ${attempt}/${max_attempts})."
  sleep "$delay"
done

echo "Instrumentation retry loop exited unexpectedly."
exit 1

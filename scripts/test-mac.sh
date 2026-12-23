#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../fusion-diagnostics/native"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
python3 build.py --models "$work/res"
files=(Sources/Engine.swift Sources/SweepView.swift Sources/FleetField.swift Sources/FleetModel.swift Sources/FleetAudit.swift)
for test in Open21Regression FleetRegression InversionRegression; do
    swiftc -O -swift-version 5 -target arm64-apple-macosx14.0 -parse-as-library "${files[@]}" "Tests/$test.swift" -o "$work/test"
    "$work/test" "$work/res" "$work/export"
done

#!/usr/bin/env bash
# Offline Linux tests only. Does not start the Windows applications.
set -euo pipefail
cd "$(dirname "$0")"
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1 DOTNET_EnableDiagnostics=0
export DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1
dotnet_bin="${DOTNET_BIN:-dotnet}"
command -v "$dotnet_bin" >/dev/null || { echo '请先安装 .NET 8 SDK。' >&2; exit 2; }
command -v gcc >/dev/null || { echo '请先安装 GCC。' >&2; exit 2; }
runtime=$("$dotnet_bin" --list-runtimes | awk '$1=="Microsoft.NETCore.App" && $2 ~ /^8[.]/ {print $2,substr($0,index($0,"[")+1)}' | sort -V | tail -n1)
[[ -n "$runtime" ]] || { echo '未找到 .NET 8 运行时。' >&2; exit 2; }
version="${runtime%% *}"
lib="${runtime#* }"; lib="${lib%]}"/"$version"
csc="${ROSLYN_CSC:-}"
if [[ -z "$csc" ]]; then
    sdk=$("$dotnet_bin" --list-sdks | awk '$1 ~ /^8[.]/ {print $1,substr($0,index($0,"[")+1)}' | sort -V | tail -n1)
    [[ -n "$sdk" ]] || { echo '未找到 .NET 8 SDK。' >&2; exit 2; }
    sdklib="${sdk#* }"; csc="${sdklib%]}"/"${sdk%% *}"/Roslyn/bincore/csc.dll
fi
[[ -f "$csc" && -d "$lib" ]] || { echo '无法定位 .NET 8 编译器或运行库。' >&2; exit 2; }
testdir=$(mktemp -d)
trap 'rm -f -- "$testdir"/{Runner.dll,Runner.runtimeconfig.json,libuser32.dll.so,results.txt,Test.dll,words.tsv,ocr.txt,adapter,test-document.txt,WindowApi.dll}; rmdir "$testdir"' EXIT
printf 'Linux .NET runtime %s, mocked native interfaces\n' "$version"
gcc -shared -fPIC -Werror -Wall tests/screen.c tests/window_api.c -o "$testdir/libuser32.dll.so"
refs=()
for f in "$lib"/*.dll; do refs+=("-r:$f"); done
"$dotnet_bin" "$csc" -noconfig -nostdlib+ -nologo -langversion:12 -main:Runner \
    "-out:$testdir/Runner.dll" "${refs[@]}" tests/Runner.cs tests/WeixinTests.cs tests/Stubs.cs ./WinBack.cs ./NativeEdit.cs ./Weixin.cs ./Router.cs ./Capabilities.cs ./Scope.cs
printf '{"runtimeOptions":{"tfm":"net8.0","framework":{"name":"Microsoft.NETCore.App","version":"%s"}}}\n' "$version" > "$testdir/Runner.runtimeconfig.json"
"$dotnet_bin" "$testdir/Runner.dll" | tee "$testdir/results.txt"
grep -Fxq 'Total: 312, failures: 0' "$testdir/results.txt"
"$dotnet_bin" "$csc" -noconfig -nostdlib+ -nologo -langversion:5 -main:WindowApi \
    "-out:$testdir/WindowApi.dll" "${refs[@]}" tests/WindowApi.cs ./Common.cs ./NativeEdit.cs
"$dotnet_bin" exec --runtimeconfig "$testdir/Runner.runtimeconfig.json" "$testdir/WindowApi.dll" | tee -a "$testdir/results.txt"
grep -Fxq 'Window API: 48, failures: 0' "$testdir/results.txt"
if [[ -n "${WB_BROKER_PYTHON:-}" ]]; then
    export WB_DOTNET="$dotnet_bin" WB_RUNNER="$testdir/Runner.dll"
    printf '%s\n' '#!/usr/bin/env bash' 'exec "$WB_DOTNET" "$WB_RUNNER" "$@"' >"$testdir/adapter"
    chmod +x "$testdir/adapter"
    "$WB_BROKER_PYTHON" -B ../tests/windows_contract.py "$testdir/adapter"
fi
if [[ "${1:-}" == --no-ocr ]]; then exit 0; fi
command -v tesseract >/dev/null || { echo '另需安装 Tesseract 和英语数据，或使用 --no-ocr。' >&2; exit 2; }
echo 'Tesseract English recognition + original WinBack.Matches'
tesseract tests/synthetic.png stdout -l eng --psm 6 tsv > "$testdir/words.tsv"
"$dotnet_bin" "$csc" -noconfig -nostdlib+ -nologo -langversion:12 -main:Test \
  "-out:$testdir/Test.dll" "${refs[@]}" tests/Test.cs tests/Runner.cs tests/WeixinTests.cs tests/Stubs.cs ./WinBack.cs ./NativeEdit.cs ./Weixin.cs ./Router.cs ./Capabilities.cs ./Scope.cs
"$dotnet_bin" exec --runtimeconfig "$testdir/Runner.runtimeconfig.json" "$testdir/Test.dll" "$testdir/words.tsv" | tee "$testdir/ocr.txt"
grep -Fxq 'Checks: 8, failures: 0' "$testdir/ocr.txt"

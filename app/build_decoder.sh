#!/bin/bash
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo 'Execute como root.'; exit 1; }
cd "$(dirname "$0")"; root=$PWD
base=/opt/sdr-smartscanner
prefix="$base/decoder-v094-5a241e3"
commit=5a241e390fb2e5828be04a3068a80881580c1422
jobs=${JOBS:-2}
[[ "$jobs" =~ ^[1-4]$ ]] || { echo 'JOBS deve estar entre 1 e 4.'; exit 1; }
[[ -x "$base/venv/bin/python" ]] || { echo 'Ambiente Python ausente.'; exit 1; }
case "${1:-}" in
  --fresh) [[ ! -e "$base/decoder" && ! -L "$base/decoder" ]] || { echo 'Motor anterior encontrado; abortando instalação limpa.'; exit 1; };;
  '') [[ -d "$base/decoder/bin" ]] || { echo 'Instalação anterior ausente.'; exit 1; };;
  *) echo 'Uso: build_decoder.sh [--fresh]'; exit 2;;
esac
for tool in git curl cmake ninja cc c++ sha512sum sha256sum strings ldd runuser flock; do
 command -v "$tool" >/dev/null || { echo "Dependência ausente: $tool. Consulte LEIA-ME-v094.md."; exit 1; }
done
exec 9>"$base/.decoder-v094-build.lock"; flock -n 9 || { echo 'Compilação já em andamento.'; exit 1; }
check_bins(){
 for name in dsd-neo dsd-neo-smartscanner dsd-neo-smartscanner-meta; do
  [[ -x "$prefix/bin/$name" ]] || return 1
  libs=$(ldd "$prefix/bin/$name") || return 1
  [[ "$libs" != *'not found'* ]] || return 1
  grep -F "=> $prefix/lib" <<< "$libs" | grep -F 'libmbe-neo' >/dev/null || return 1
  timeout 20s runuser -u smartscanner -- "$prefix/bin/$name" -h >/dev/null 2>&1 || return 1
 done
 strings "$prefix/bin/dsd-neo-smartscanner" | grep -F 'SS1 %s %d' >/dev/null || return 1
 strings "$prefix/bin/dsd-neo-smartscanner-meta" | grep -F 'SS2 %s %d' >/dev/null || return 1
}
if [[ -e "$prefix" || -L "$prefix" ]]; then
 [[ -f "$prefix/.smartscanner-build" && $(cat "$prefix/.smartscanner-build") == "$commit" ]] && check_bins || {
  echo "Prefixo existente inválido: $prefix. Não foi sobrescrito."; exit 1; }
 echo "Motor v0.9.4 já compilado e verificado."; exit 0
fi
install -d -m 755 "$base/decoder-src"
work=$(mktemp -d "$base/decoder-src/build-v094.XXXXXX")
chmod 755 "$work"
cleanup(){ rc=$?; if (( rc )); then rm -rf -- "$prefix"; echo "Falha de compilação. Motor anterior intocado. Logs/fontes: $work" >&2; fi; }
trap cleanup EXIT
mkdir -m 755 "$prefix"
mkdir "$work"/{dsd,mbelib,pffft,tetra}
echo "Compilação isolada em $work (JOBS=$jobs)."
git -C "$work/dsd" init -q
git -C "$work/dsd" fetch --depth=1 https://github.com/arancormonk/dsd-neo.git "$commit"
git -C "$work/dsd" checkout --detach FETCH_HEAD
[[ $(git -C "$work/dsd" rev-parse HEAD) == "$commit" ]]
fetch(){
 local dest=$1 url=$2 checksum=$3 hashcmd=$4
 curl --fail --location --retry 3 --connect-timeout 30 --proto '=https' --output "$work/$dest.tar.gz" "$url"
 printf '%s  %s\n' "$checksum" "$work/$dest.tar.gz" | "$hashcmd" -c -
 tar -xzf "$work/$dest.tar.gz" -C "$work/$dest" --strip-components=1 --no-same-owner
}
fetch mbelib https://codeload.github.com/arancormonk/mbelib-neo/tar.gz/4fd42bd0fe379c4cbef8ab7b5a8b6a06c5e11385 f4f3a654e01e64e7cb95ec93e44006bb2f3d9d5b88bda4f470730601083a971b0f6230d7f29cf3f652db5d927925dfcd1a9ff6cc10b1391ca7dbf620e650f239 sha512sum
fetch pffft https://codeload.github.com/arancormonk/pffft-neo/tar.gz/e8596da7ce2b28b325b3224bf95bcf88427aefbb db95437f1deb7022cc5c551a35743e94635c6bf9e1124c6ab710a7ba727a7c09 sha256sum
printf '%s  %s\n' 9815e321c2380a7893818065ed5e235821d2fac57a66a2181c451701999944649ec41eb4141ec0029b8a62f899d40372a9f7a3f07d74548913bff0675a7f0fbd "$work/pffft.tar.gz" | sha512sum -c -
fetch tetra https://codeload.github.com/MidnightBlueLabs/TETRA_crypto/tar.gz/defed030f6155ac70ff5d8bea97b348cb92ee1f6 41043b60890297f87b5cfc9d3b2d06eec57fe89022ce676fe1ca393e00b814c0 sha256sum
cmake -S "$work/mbelib" -B "$work/mbe-build" -G Ninja \
 -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib \
 -DBUILD_SHARED_LIBS=ON -DMBELIB_BUILD_TESTS=OFF -DMBELIB_BUILD_EXAMPLES=OFF -DMBELIB_BUILD_DOCS=OFF \
 -DFETCHCONTENT_SOURCE_DIR_MBELIB_PFFFT="$work/pffft" -DFETCHCONTENT_FULLY_DISCONNECTED=ON
nice -n 10 cmake --build "$work/mbe-build" -j "$jobs"
cmake --install "$work/mbe-build"
cmake -S "$work/dsd" -B "$work/dsd-build" -G Ninja \
 -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_INSTALL_LIBDIR=lib \
 -DBUILD_TESTING=OFF -DCMAKE_PREFIX_PATH="$prefix" \
 "-DCMAKE_BUILD_RPATH=$prefix/lib;$prefix/lib64" "-DCMAKE_INSTALL_RPATH=$prefix/lib;$prefix/lib64" \
 -DDSD_ENABLE_RTLSDR=ON -DDSD_REQUIRE_RTLSDR=ON -DDSD_ENABLE_QT_UI=OFF \
 -DDSD_WARNINGS_AS_ERRORS=OFF -DDSD_ENABLE_LTO=OFF \
 -DFETCHCONTENT_SOURCE_DIR_DSD_PFFFT="$work/pffft" -DFETCHCONTENT_SOURCE_DIR_DSD_TETRA_CRYPTO="$work/tetra" \
 -DFETCHCONTENT_FULLY_DISCONNECTED=ON
nice -n 10 cmake --build "$work/dsd-build" --target dsd-neo -j "$jobs"
# The upstream install retains legal notices along with the original FM CLI.
cmake --install "$work/dsd-build"
bin="$work/dsd-build/apps/dsd-cli/dsd-neo"
# Reproduce the two validated bridge variants, by applying the exact pinned patch.
(cd "$work/dsd" && git apply --check "$root/decoder-patch/voice.patch" && git apply "$root/decoder-patch/voice.patch")
for variant in ss1 ss2; do
 install -m 644 "$root/decoder-patch/$variant.h" "$work/dsd/include/dsd-neo/core/smartscanner_frame.h"
 nice -n 10 cmake --build "$work/dsd-build" --target dsd-neo -j "$jobs"
 if [[ "$variant" == ss1 ]]; then dest=dsd-neo-smartscanner; marker='SS1 %s %d'; else dest=dsd-neo-smartscanner-meta;marker='SS2 %s %d';fi
 strings "$bin" | grep "$marker" >/dev/null
 install -m 755 "$bin" "$prefix/bin/$dest"
done
check_bins
# Preserve the exact source checkout, with the final bridge, for local verification.
printf '%s\n' "$work/dsd" > "$prefix/.smartscanner-source"
printf '%s\n' "$commit" > "$prefix/.smartscanner-build"
echo "Motor novo pronto: $prefix. Nenhum serviço ou configuração alterado."

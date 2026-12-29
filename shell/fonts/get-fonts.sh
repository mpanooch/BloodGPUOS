#!/bin/sh
# Downloads the open-licence (SIL OFL) fonts gpuos uses from the Google Fonts repository.
cd "$(dirname "$(readlink -f "$0")")"
get() { [ -f "$2" ] || curl -sfL -o "$2" "https://github.com/google/fonts/raw/main/ofl/$1"; }
get rajdhani/Rajdhani-Medium.ttf Rajdhani-Medium.ttf
get rajdhani/Rajdhani-SemiBold.ttf Rajdhani-SemiBold.ttf
get rajdhani/Rajdhani-Bold.ttf Rajdhani-Bold.ttf
get rajdhani/OFL.txt OFL-Rajdhani.txt
get "exo2/Exo2%5Bwght%5D.ttf" Exo2-Variable.ttf
get exo2/OFL.txt OFL-Exo2.txt
echo "fonts ready"

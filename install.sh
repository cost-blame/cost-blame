#!/bin/sh
# Installs git burn for your user only: curl -fsSL .../install.sh | sh
# It is one file. To remove it, delete that file.
set -eu

main() {
  url="${GIT_BURN_URL:-https://raw.githubusercontent.com/hemenduroy/git-burn/main/git-burn}"
  folder="${GIT_BURN_FOLDER:-$HOME/.local/bin}"

  command -v git > /dev/null || stop "git burn needs git"
  command -v python3 > /dev/null || stop "git burn needs Python 3.9 or later"
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' ||
    stop "git burn needs Python 3.9 or later, and python3 is $(python3 --version)"

  mkdir -p "$folder"
  new_file=$(mktemp "$folder/.git-burn.XXXXXX")
  trap 'rm -f "$new_file"' EXIT
  curl -fsSL "$url" -o "$new_file" || stop "could not download $url"
  chmod 755 "$new_file"
  version=$(python3 "$new_file" --version) || stop "the download is not git burn"
  mv "$new_file" "$folder/git-burn"
  echo "Installed $version in $folder"

  case ":$PATH:" in
    *":$folder:"*) echo "Try it in any repo: git burn -h" ;;
    *) echo "Now add this line to your shell's settings, such as ~/.zshrc or ~/.bashrc:"
       echo "  export PATH=\"$folder:\$PATH\"" ;;
  esac
}

stop() {
  echo "$1" >&2
  exit 1
}

main

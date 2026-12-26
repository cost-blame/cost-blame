#!/bin/sh
# Installs git burn for your user only: curl -fsSL .../install.sh | sh
# It is one file. To remove it, delete that file, and ~/.local/share/git-burn if it is there.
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
    *":$folder:"*) echo "Try it in any repo: git burn app.py" ;;
    *) add_to_path ;;
  esac
}

# So that a new terminal finds git burn. Adds one line to the shell's settings, and only once.
add_to_path() {
  line="export PATH=\"$folder:\$PATH\""
  case "${SHELL:-}" in
    */zsh) settings="${ZDOTDIR:-$HOME}/.zshrc" ;;
    */bash) settings="$HOME/.bashrc"
            if [ "$(uname)" = Darwin ]; then
              settings="$HOME/.bash_profile"
              # Bash skips .profile once there is a .bash_profile, so do not create one next to it.
              if [ ! -f "$settings" ] && [ -f "$HOME/.profile" ]; then settings="$HOME/.profile"; fi
            fi ;;
    */fish) settings="${XDG_CONFIG_HOME:-$HOME/.config}/fish/conf.d/git-burn.fish"
            line="fish_add_path \"$folder\""
            mkdir -p "$(dirname "$settings")" ;;
    *) settings="$HOME/.profile" ;;
  esac
  if ! grep -qsF "$line" "$settings"; then
    printf '\n# Added by git burn\n%s\n' "$line" >> "$settings" ||
      stop "could not write to $settings. Add this line to it: $line"
    echo "Added $folder to your PATH, in $settings"
  fi
  echo "Open a new terminal, then try it in any repo: git burn app.py"
}

stop() {
  echo "$1" >&2
  exit 1
}

main

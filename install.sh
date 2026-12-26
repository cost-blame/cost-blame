#!/bin/sh
# Installs cost-blame for your user only: curl -fsSL .../install.sh | sh
# It is one file. To remove it, delete that file, and ~/.local/share/cost-blame if it is there.
set -eu

main() {
  # The last release, which was tested. Until there is one, the newest version.
  repo="cost-blame/cost-blame"
  release="https://github.com/$repo/releases/latest/download/git-cost-blame"
  newest="https://raw.githubusercontent.com/$repo/main/git-cost-blame"
  folder="${COST_BLAME_FOLDER:-$HOME/.local/bin}"

  command -v git > /dev/null || stop "cost-blame needs git"
  command -v python3 > /dev/null || stop "cost-blame needs Python 3.9 or later"
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' ||
    stop "cost-blame needs Python 3.9 or later, and python3 is $(python3 --version)"

  mkdir -p "$folder"
  new_file=$(mktemp "$folder/.cost-blame.XXXXXX")
  trap 'rm -f "$new_file"' EXIT
  if [ -n "${COST_BLAME_URL:-}" ]; then
    curl -fsSL "$COST_BLAME_URL" -o "$new_file" || stop "could not download $COST_BLAME_URL"
  else
    curl -fsSL "$release" -o "$new_file" 2> /dev/null || curl -fsSL "$newest" -o "$new_file" ||
      stop "could not download cost-blame from $newest"
  fi
  chmod 755 "$new_file"
  version=$(python3 "$new_file" --version) || stop "the download is not cost-blame"
  mv "$new_file" "$folder/git-cost-blame"
  echo "Installed $version in $folder"

  case ":$PATH:" in
    *":$folder:"*) echo "Try it in any repo: git cost-blame app.py" ;;
    *) add_to_path ;;
  esac
  # Asks which machine the code runs on, if somebody is there to answer.
  if [ -t 1 ] && (: < /dev/tty) 2> /dev/null && ! git config --get cost-blame.machine > /dev/null; then
    "$folder/git-cost-blame" machine < /dev/tty
  fi
  echo "To let your coding agents use it: git cost-blame setup"
}

# So that a new terminal finds cost-blame. Adds one line to the shell's settings, and only once.
add_to_path() {
  line="export PATH=\"$folder:\$PATH\""
  case "${SHELL:-}" in
    */zsh) add_line "${ZDOTDIR:-$HOME}/.zshrc" ;;
    */fish)
      line="fish_add_path \"$folder\""
      mkdir -p "${XDG_CONFIG_HOME:-$HOME/.config}/fish/conf.d"
      add_line "${XDG_CONFIG_HOME:-$HOME/.config}/fish/conf.d/cost-blame.fish" ;;
    *)
      # Bash reads .bashrc in a window, and only the first of these when you log in.
      login_settings="$HOME/.profile"
      for name in .bash_login .bash_profile; do
        if [ -f "$HOME/$name" ]; then login_settings="$HOME/$name"; fi
      done
      add_line "$login_settings"
      case "${SHELL:-}" in */bash) add_line "$HOME/.bashrc" ;; esac ;;
  esac
  echo "Open a new terminal, then try it in any repo: git cost-blame app.py"
}

add_line() {
  if ! grep -qsF "$line" "$1"; then
    printf '\n# Added by cost-blame\n%s\n' "$line" >> "$1" ||
      stop "could not write to $1. Add this line to it: $line"
    echo "Added $folder to your PATH, in $1"
  fi
}

stop() {
  echo "$1" >&2
  exit 1
}

main

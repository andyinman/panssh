#!/usr/bin/env bash
# readx - part of panssh.
# Test with: cmd=$(bash --init-file readx.source.sh | tail -n1); echo "cmd: $cmd"

[[ "${BASH_SOURCE[0]}" != "${0}" ]] || {
  echo "This script should not be executed directly." >&2
  exit 1
}

# Some systems (e.g. Debian/Ubuntu) read /etc/bash.bashrc even with --init-file,
# and that may install prompt hooks which write to stdout (e.g. VTE terminal
# integration on Ubuntu 26.04). Our stdout is captured by the parent script,
# so: disable such hooks, keep the real stdout on fd 3 for the result only,
# and send any other output to the terminal.
unset PROMPT_COMMAND PS0
trap - DEBUG
exec 3>&1 1>&2

# Find and include the bash_completion script.
_readx_include_bash_completion() {
  # Detect OS type
  local OS_TYPE=$(uname -s)

  # List of potential bash_completion entrypoints.
  local completion_paths=()

  if [[ "$OS_TYPE" == "Darwin" ]]; then
    # macOS. Check common locations for both Silicon and Intel.
    completion_paths+=(
      /opt/homebrew/etc/profile.d/bash_completion.sh       # Homebrew bash-completion@2 (Silicon)
      /usr/local/etc/profile.d/bash_completion.sh          # Homebrew bash-completion@2 (Intel)
      /opt/homebrew/etc/bash_completion                    # Older Homebrew (Silicon)
      /usr/local/etc/bash_completion                       # Older Homebrew (Intel)
    )
  else
    # Linux or similar, check common locations.
    completion_paths+=(
      /etc/profile.d/bash_completion.sh                    # bash-completion@2
      /etc/bash_completion                                 # Traditional
      /usr/share/bash-completion/bash_completion           # Common fallback
    )
  fi

  # Source the first matching, readable, non-empty file found.
  for path in "${completion_paths[@]}"; do
    if [[ -s "$path" ]]; then
      source "$path" && return 0
    fi
  done

  # First time only, report a warning.
  if (( READX_FIRST_TIME == 1 )); then
    echo -e "🟡 Local bash_completion script was not found.\n" >&2
  fi

  return 1
}

# Override a completion.
_readx_override_completion() {
  local args=("$@")
  local len=${#args[@]}

  # Split complete+options from the key parameters. 
  local complete=("${args[@]:0:len-3}")
  local type="${args[$((len - 3))]}"
  local function="${args[$((len - 2))]}"
  local command="${args[$((len - 1))]}"

  # We handle only -F type.
  [[ "$type" != "-F" ]] && return

  # Use our complete function instead.
  $complete -o filenames -o nospace -o default $type _readx_complete $command
}

# Loop through existing completions and override them.
_readx_override_completions() {
  local line
  while IFS= read -r line; do
    _readx_override_completion $line
  done < <(complete -p)
}

# Remove shell quoting (quotes and backslashes) from a word as typed.
# An unmatched quote is allowed, since the word may be incomplete.
_readx_dequote() {
  local str="$1" char out="" quote="" i

  for (( i = 0; i < ${#str}; i++ )); do
    char="${str:i:1}"
    if [[ -n "$quote" ]]; then
      # Inside quotes.
      if [[ "$char" == "$quote" ]]; then
        quote=""
      elif [[ "$quote" == '"' && "$char" == '\' && "${str:i+1:1}" == [\"\\\$\`] ]]; then
        out+="${str:i+1:1}"; (( i++ ))
      else
        out+="$char"
      fi
    elif [[ "$char" == [\"\'] ]]; then
      quote="$char"
    elif [[ "$char" == '\' ]]; then
      (( i++ )); out+="${str:i:1}"
    else
      out+="$char"
    fi
  done

  printf '%s' "$out"
}

# File and directory name completion.
_readx_complete() {
  local partial path prefix="" cd_home="" i

  (( COMP_CWORD >= 0 )) && partial="${COMP_WORDS[COMP_CWORD]}"

  if [[ -n "${_READX_PARTIAL_LAST+x}" ]] \
  && [[ "$partial" == "$_READX_PARTIAL_LAST" ]]; then
    # The partial matches the last completion - reuse cached results.
    COMPREPLY=( "${_READX_RESULTS_LAST[@]}" )
    return
  fi

  # Get the path as typed, without shell quoting.
  path=$(_readx_dequote "$partial")

  # For a path starting with ~/ list relative to the remote home directory.
  if [[ "$path" == "~/"* ]]; then
    prefix="~/"
    path="${path#"~/"}"
    cd_home="cd ~ && "
  fi

  # Use ls -AdLpv1 to list completions (dirs have trailing slashes), one per
  # line. The path is quoted so that it is never interpreted by the remote shell.
  mapfile -t COMPREPLY < <(
    _readx_exec "${cd_home}ls -AdLpv1 -- $(printf '%q' "$path")* 2>/dev/null"
  )

  # Restore any ~/ prefix.
  for i in "${!COMPREPLY[@]}"; do
    COMPREPLY[i]="$prefix${COMPREPLY[i]}"
  done

  _READX_PARTIAL_LAST="$partial"
  _READX_RESULTS_LAST=( "${COMPREPLY[@]}" )
}

# Run the given command on the remote host.
# READX_EXEC, REMOTE_ENV and CWD should be set by the parent script.
# The command replaces the last %s in READX_EXEC (not used as a printf format,
# since it may contain other % characters).
# Stdin is /dev/null, so that ssh can't consume keys typed meanwhile.
_readx_exec() {
    local cmd=$(printf '%q' "export $REMOTE_ENV && cd $(printf '%q' "$CWD") && $1")
    eval "${READX_EXEC%\%s*}$cmd${READX_EXEC##*%s}" </dev/null
    return $?
}

# Called via `bind` when ENTER is pressed.
_readx_enter() {
  local status="$?"
  history -s "$READLINE_LINE"
  echo "$READLINE_LINE" >&3
  exit $status 2>/dev/null
}

# Include the bash_completion script if available.
_readx_include_bash_completion

# Set up our overrides.
_readx_override_completions

# Bind ENTER key to capture input and exit.
bind -x '"\r": _readx_enter'

# Set prompt provided by the parent script.
[[ -n "$READX_PROMPT" ]] && PS1="$READX_PROMPT" || PS1="\$ "

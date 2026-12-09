#!/usr/bin/env bash
# Put Vivado 2025.1 on PATH. Source it: `. scripts/vivado_env.sh`.
# Uses $VIVADO_SETTINGS when set, otherwise the first settings64.sh found under the usual install roots.

_vivado_settings="${VIVADO_SETTINGS:-}"
if [ -z "$_vivado_settings" ]; then
    for _root in /tools/Xilinx /opt/Xilinx /tools/AMD /opt/AMD "$HOME/Xilinx"; do
        if [ -f "$_root/2025.1/Vivado/settings64.sh" ]; then
            _vivado_settings="$_root/2025.1/Vivado/settings64.sh"
            break
        fi
    done
fi

if [ -z "$_vivado_settings" ] || [ ! -f "$_vivado_settings" ]; then
    echo "vivado_env.sh: Vivado 2025.1 not found; set VIVADO_SETTINGS=<path>/settings64.sh" >&2
    unset _vivado_settings _root
    return 1 2>/dev/null || exit 1
fi

# shellcheck source=/dev/null
. "$_vivado_settings" >/dev/null
export VIVADO_SETTINGS="$_vivado_settings"
unset _vivado_settings _root

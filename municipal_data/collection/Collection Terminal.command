#!/bin/zsh
set -eu
here=${0:A:h}
exec "$here/../expansion_2020/.runtime/bin/python" -Bu "$here/console_log.py"

#!/bin/sh
# tt_run.sh <prefix> <seconds to wait>: listen for the test track, record it, analyse
S=$(dirname "$0"); P="$1"; CAMUSB=/sys/bus/usb/devices/3-4.1.3.3
sudo -n sh -c "echo on > $CAMUSB/power/control"
rm -f "$P.wide" "$P.sel" "$P.raw" "$P.pts" "$P.pkl" "$P.ev" "$P.log" "$P.fflog" "$P.pwtop"
python3 -I "$S/tt_watch.py" "$S" "$P" "$2" "$S/../test/kbviz-test-track.wav"; rc=$?
sudo -n sh -c "echo auto > $CAMUSB/power/control"
[ $rc = 0 ] && python3 -I "$S/reduce.py" "$P" 20 .sel && python3 -I "$S/tt_an.py" "$S" "$P"

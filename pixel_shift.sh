#!/bin/bash
shift_x=$(printf "%.4f" $(echo "scale=4; -0.001 + (0.002 * $RANDOM / 32767)" | bc -l))
shift_y=$(printf "%.4f" $(echo "scale=4; -0.001 + (0.002 * $RANDOM / 32767)" | bc -l))
echo "{ \"command\": [\"set_property\", \"video-pan-x\", $shift_x] }" | socat - /tmp/mpv-socket
echo "{ \"command\": [\"set_property\", \"video-pan-y\", $shift_y] }" | socat - /tmp/mpv-socket

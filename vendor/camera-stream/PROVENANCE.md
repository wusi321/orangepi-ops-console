# Camera stream helper — vendor source and changes

This directory is the modified `Peripherals/Camera/MIPICamera` sample from:

- Source: <https://gitee.com/ascend/EdgeAndRobotics>
- Commit: `c634051f2e1d2b3ac9dc7e332e217cfcf58ff51a`
- License: Apache-2.0 (see `LICENSE` and `NOTICE` in this directory)

The vendor README and most source files are unchanged. The local changes are:

1. `CMakeLists.txt`
   - executable renamed to `vi_stream`;
   - `/usr/local/Ascend/driver/lib64` added to the link search path;
   - `-Wl,--allow-shlib-undefined` added for linking against the board CANN
     runtime libraries.
2. `vi_with_sensor.c`
   - optional `VI_STREAM` mode: after `start_camera`, repeatedly read the
     selected VI pipe, write NV21 frames to an ffmpeg process stdin, and send
     the encoded MJPEG stream to fd 3 (`exec 3>&1` in the SSH command);
   - default stream pipe is 2 (CAMERA1), fps 15, output 960x540 MJPEG;
   - signal handlers stop the loop cleanly; the process avoids a hanging
     `StopVi` when the unused CAMERA0 slot has no sensor.

The code does **not** modify camera drivers, DTB, ISP tuning or firmware. It
uses the installed `libsns_imx219`/`libsns_imx477` libraries and the CANN
runtime. Use `tools/deploy_camera_stream.py` to upload and rebuild it on the
board over SSH.

Build notes:

- Board include root must be `/usr/local/Ascend/ascend-toolkit/latest/runtime/include`
  on this image (the `acl/media/hi_media_*.h` headers are there).
- Render libraries: `/usr/local/Ascend/ascend-toolkit/latest/aarch64-linux/lib64`
  and sensor libraries: `/usr/local/Ascend/driver/lib64`.
- Example deploy env: `BOARD_HOST=192.168.76.200`, `BOARD_PASS=...`.
- `vi_stream` must be launched with fd 3 connected to the MJPEG consumer;
  the dashboard's `camera_stream.py` does this through the SSH channel.

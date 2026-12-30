MyTube Portable Binaries
=========================

Place the following Windows binaries inside this folder (all ignored by Git):

  ./bin/ffmpeg.exe       (from static essentials build, e.g. gyan.dev/ffmpeg/builds)
  ./bin/ffprobe.exe      (from the same ffmpeg build)
  ./bin/mpv/mpv.exe      (extracted from shinchiro/mpv-winbuild-cmake release so
                          helper files stay beside mpv.exe)

Fallback: ./bin/mpv.exe is also recognized by the binary resolver.

MyTube still launches and browses cleanly if any binary is missing, showing a
dismissible setup banner listing what is missing and where to place it.

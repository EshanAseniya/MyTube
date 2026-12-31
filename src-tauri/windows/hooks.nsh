; MyTube custom NSIS installer and uninstaller lifecycle hooks.
; Included by Tauri v2's generated installer.nsi before product defines, so all
; references to ${PRODUCTNAME}, ${MAINBINARYNAME}, and ${BUNDLEID} stay inside
; !macro bodies (expanded later inside Section Install / Section Uninstall).

!macro _MYTUBE_STOP_PROCESSES
  Push $0
  Push $1
  ; RequestExecutionLevel is currentUser, so taskkill only affects the current user's processes.
  ; Try graceful WM_CLOSE first, then force-terminate MyTube and its frozen sidecar so a
  ; minimized-to-tray instance never blocks file replacement or uninstallation.
  nsExec::ExecToStack '"$SYSDIR\taskkill.exe" /IM "${MAINBINARYNAME}.exe"'
  Pop $0
  Pop $1
  Sleep 300
  nsExec::ExecToStack '"$SYSDIR\taskkill.exe" /F /IM "${MAINBINARYNAME}.exe"'
  Pop $0
  Pop $1
  nsExec::ExecToStack '"$SYSDIR\taskkill.exe" /F /IM "mytube-backend.exe"'
  Pop $0
  Pop $1
  Sleep 300
  Pop $1
  Pop $0
!macroend

!macro NSIS_HOOK_PREINSTALL
  ; 1. Stop any running MyTube or backend sidecar instances for the current user.
  !insertmacro _MYTUBE_STOP_PROCESSES

  ; 2. If existing user data is present and the installer is interactive, ask whether
  ;    to keep & migrate existing libraries/data (Recommended) or perform a Fresh install.
  SetShellVarContext current
  ${IfNot} ${Silent}
  ${AndIf} $PassiveMode <> 1
  ${AndIf} $UpdateMode <> 1
  ${AndIf} ${FileExists} "$LOCALAPPDATA\${BUNDLEID}\mytube.db"
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON1 \
      "Existing ${PRODUCTNAME} data was found at:$\r$\n$LOCALAPPDATA\${BUNDLEID}$\r$\n$\r$\nClick YES to Keep & migrate existing libraries/data (Recommended).$\r$\n$\r$\nClick NO for a Fresh install (deletes existing ${PRODUCTNAME} database, cache, mpv config, logs, and backups - your video files on disk are NEVER touched)." \
      IDYES mytube_keep_existing_data

    ; Require explicit second confirmation before deleting any app data (default = NO).
    MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 \
      "Confirm Fresh Install:$\r$\n$\r$\nThis will permanently delete your existing ${PRODUCTNAME} database, cache, settings, mpv config, logs, and backups in:$\r$\n$LOCALAPPDATA\${BUNDLEID}$\r$\n$\r$\nYour video files on disk will NEVER be touched.$\r$\n$\r$\nAre you sure you want to delete existing ${PRODUCTNAME} data?" \
      IDNO mytube_keep_existing_data

    ; Explicitly confirmed Fresh Install: remove only MyTube data directory contents.
    Delete "$LOCALAPPDATA\${BUNDLEID}\mytube.db"
    Delete "$LOCALAPPDATA\${BUNDLEID}\mytube.db-wal"
    Delete "$LOCALAPPDATA\${BUNDLEID}\mytube.db-shm"
    Delete "$LOCALAPPDATA\${BUNDLEID}\mytube.db-journal"
    Delete "$LOCALAPPDATA\${BUNDLEID}\window-state.json"
    RMDir /r "$LOCALAPPDATA\${BUNDLEID}\cache"
    RMDir /r "$LOCALAPPDATA\${BUNDLEID}\mpv"
    RMDir /r "$LOCALAPPDATA\${BUNDLEID}\logs"
    RMDir /r "$LOCALAPPDATA\${BUNDLEID}\backups"

    mytube_keep_existing_data:
  ${EndIf}
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  ; Stop any running MyTube or backend sidecar instances for the current user before removing files.
  !insertmacro _MYTUBE_STOP_PROCESSES
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ; Unconditionally remove the per-user Windows Startup entry if present.
  ; User data in $LOCALAPPDATA\${BUNDLEID} is preserved by default unless the user
  ; explicitly checks Tauri's "Delete app data" option on the uninstall confirmation page.
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "${PRODUCTNAME}"
  ClearErrors
!macroend

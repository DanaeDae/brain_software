Var eegExistingDir
Var eegExistingVersion
Var eegExistingSpec
Var eegTargetSpec
Var eegReplacementShown

!macro customInit
  Call EegReadInstallation
!macroend

!macro EEG_REPLACEMENT_FUNCTIONS
  Function EegReadInstallation
    ReadRegStr $eegExistingDir ${EEG_INSTALL_ROOT} "${INSTALL_REGISTRY_KEY}" "InstallLocation"
    ReadRegStr $eegExistingVersion ${EEG_INSTALL_ROOT} "${UNINSTALL_REGISTRY_KEY}" "DisplayVersion"
    ReadRegStr $0 ${EEG_INSTALL_ROOT} "${UNINSTALL_REGISTRY_KEY}" "UninstallString"
    ${If} $eegExistingDir == ""
    ${AndIf} $eegExistingVersion == ""
    ${AndIf} $0 == ""
      ${If} ${Silent}
        Push "$INSTDIR"
        Call EegCheckFreshDirectory
        Pop $0
        ${If} $0 != "1"
          SetErrorLevel 2
          Quit
        ${EndIf}
      ${EndIf}
      ClearErrors
      Return
    ${EndIf}

    System::Call 'kernel32::GetFullPathNameW(w "$eegExistingDir", i ${NSIS_MAX_STRLEN}, w .r1, p 0)i.r2'
    ${GetRoot} "$eegExistingDir" $0
    ${If} $2 = 0
    ${OrIf} $2 >= ${NSIS_MAX_STRLEN}
      StrCpy $0 ""
    ${ElseIf} $eegExistingDir != $1
    ${AndIf} $eegExistingDir != "$1\"
      StrCpy $0 ""
    ${EndIf}
    ${If} $0 == ""
    ${OrIf} $eegExistingDir == "$0"
    ${OrIf} $eegExistingDir == "$0\"
      MessageBox MB_OK|MB_ICONSTOP "无法确认原安装目录，请修复现有安装记录后重试。" /SD IDOK
      SetErrorLevel 2
      Quit
    ${EndIf}

    InstallerUi::CompareVersions /NOUNLOAD "${VERSION}" "$eegExistingVersion"
    Pop $0
    ${If} $0 == "invalid"
      MessageBox MB_OK|MB_ICONSTOP "无法确认当前安装版本，请修复现有安装记录后重试。" /SD IDOK
      SetErrorLevel 2
      Quit
    ${ElseIf} $0 == "-1"
      MessageBox MB_OK|MB_ICONSTOP "当前版本为 $eegExistingVersion，不能用较旧的 ${VERSION} 替换。" /SD IDOK
      SetErrorLevel 2
      Quit
    ${EndIf}

    ${If} ${Silent}
      SetErrorLevel 2
      Quit
    ${EndIf}

    StrCpy $INSTDIR $eegExistingDir
    ${GetRoot} "$eegExistingDir" $0
    StrLen $1 $0
    ${If} $1 = 2
      System::Call 'kernel32::GetVolumeInformationW(w "$0\", p 0, i 0, p 0, p 0, p 0, p 0, i 0)i.r1'
      ${If} $1 = 0
        Call EegUnavailableDirectory
      ${EndIf}
    ${EndIf}
    ReadRegStr $eegExistingSpec ${EEG_INSTALL_ROOT} "${INSTALL_REGISTRY_KEY}" "EegProductSpec"
    ${If} $eegExistingSpec == ""
      InstallerUi::ReadInstalledSpecification /NOUNLOAD "$eegExistingDir\resources\backend\_internal\eeg_backend\resources\release.json"
      Pop $eegExistingSpec
    ${EndIf}
    ${If} $eegExistingSpec == ""
      StrCpy $eegExistingSpec "规格未知"
    ${ElseIf} $eegExistingSpec == "full"
      StrCpy $eegExistingSpec "全量版"
    ${EndIf}
    StrCpy $eegTargetSpec "${EEG_PRODUCT_SPEC}"
    ${If} $eegTargetSpec == "full"
      StrCpy $eegTargetSpec "全量版"
    ${EndIf}
    ClearErrors
  FunctionEnd

  Function EegBeforeInstall
    ${If} $eegExistingDir == ""
      Return
    ${EndIf}

    ${If} $eegReplacementShown != "1"
      MessageBox MB_OKCANCEL|MB_ICONQUESTION "将替换现有安装。$\r$\n当前版本：$eegExistingSpec $eegExistingVersion$\r$\n将安装：$eegTargetSpec ${VERSION}$\r$\n安装位置：$eegExistingDir" /SD IDCANCEL IDOK check_record
      SetErrorLevel 1
      Quit
    ${EndIf}

    check_record:
    ReadRegStr $0 ${EEG_INSTALL_ROOT} "${INSTALL_REGISTRY_KEY}" "InstallLocation"
    ReadRegStr $1 ${EEG_INSTALL_ROOT} "${UNINSTALL_REGISTRY_KEY}" "DisplayVersion"
    ${If} $0 != $eegExistingDir
    ${OrIf} $1 != $eegExistingVersion
      MessageBox MB_OK|MB_ICONSTOP "现有安装信息已变化，请重新打开安装程序。" /SD IDOK
      SetErrorLevel 2
      Quit
    ${EndIf}

    StrCpy $INSTDIR $eegExistingDir
    ClearErrors
    CreateDirectory "$INSTDIR"
    IfErrors unavailable
    GetTempFileName $0 "$INSTDIR"
    IfErrors unavailable
    Delete "$0"
    IfErrors unavailable
    Return

    unavailable:
    Call EegUnavailableDirectory
  FunctionEnd

  Function EegUnavailableDirectory
    MessageBox MB_OK|MB_ICONSTOP "无法写入原安装目录。请检查磁盘是否在线，以及目录是否可写。$\r$\n$eegExistingDir" /SD IDOK
    SetErrorLevel 2
    Quit
  FunctionEnd

  Function EegConfirmDirectory
    ${If} $eegExistingDir != ""
      Return
    ${EndIf}
    ; NSIS copies the directory edit into $INSTDIR after this callback.
    System::Call 'user32::GetWindowTextW(p $mui.DirectoryPage.Directory, w .r0, i ${NSIS_MAX_STRLEN})'
    Push "$0"
    Call EegCheckFreshDirectory
    Pop $0
    ${If} $0 != "1"
      MessageBox MB_OK|MB_ICONSTOP "请选择一个空文件夹或新建安装文件夹。卸载时会清理该安装目录。"
      Abort
    ${EndIf}
    ClearErrors
  FunctionEnd

  Function EegCheckFreshDirectory
    Pop $0
    ; The standard uninstaller removes the entire installation directory.
    ${GetRoot} "$0" $1
    ${If} $1 == ""
    ${OrIf} $0 == $1
    ${OrIf} $0 == "$1\"
      Push "0"
      Return
    ${EndIf}

    ClearErrors
    FindFirst $1 $2 "$0\*"
    IfErrors check_missing
    find_entry:
      StrCmp $2 "." next_entry
      StrCmp $2 ".." next_entry
      FindClose $1
      Push "0"
      Return
    next_entry:
      FindNext $1 $2
      IfErrors empty_directory
      Goto find_entry
    empty_directory:
      FindClose $1
      Push "1"
      Return
    check_missing:
      System::Call 'kernel32::GetFileAttributesW(w "$0")i.r1 ?e'
      Pop $2
      ${If} $1 = -1
        ${If} $2 = 2
        ${OrIf} $2 = 3
          Push "1"
          Return
        ${EndIf}
      ${EndIf}
      Push "0"
  FunctionEnd
!macroend

!include "FileFunc.nsh"

!ifndef BUILD_UNINSTALLER
  !define EEG_INSTALL_ROOT HKLM
  !ifndef EEG_PRODUCT_SPEC
    !define EEG_PRODUCT_SPEC "full"
  !endif
  !include /CHARSET=UTF8 "${__FILEDIR__}\setup-ui\wizard.nsh"
!endif

!macro customInstall
  !ifndef BUILD_UNINSTALLER
    ${If} $eegSetupDpi > 0
      InstallerUi::Finalizing /NOUNLOAD $mui.InstFilesPage.ProgressBar
    ${EndIf}
  !endif
  ReadEnvStr $2 "ProgramData"
  StrCmp $2 "" eeg_data_error
  ClearErrors
  CreateDirectory "$2\Aible\DigitalEEG\data"
  IfErrors eeg_data_error
  nsExec::ExecToStack '"$SYSDIR\icacls.exe" "$2\Aible\DigitalEEG\data" /grant "*S-1-5-32-545:(OI)(CI)M"'
  Pop $0
  Pop $1
  StrCmp $0 "0" eeg_data_ok
  eeg_data_error:
    MessageBox MB_ICONSTOP "无法配置程序数据目录权限，安装无法继续。"
    Abort
  eeg_data_ok:
  ; Record this installation, never the first application launch or build time.
  ${GetTime} "" "LS" $0 $1 $2 $3 $4 $5 $6
  IfErrors eeg_installation_error
  IntFmt $0 "%02u" $0
  IntFmt $1 "%02u" $1
  IntFmt $4 "%02u" $4
  IntFmt $5 "%02u" $5
  IntFmt $6 "%02u" $6
  ClearErrors
  FileOpen $7 "$INSTDIR\installation.json" w
  IfErrors eeg_installation_error
  FileWrite $7 '{$\"installed_at$\":$\"$2-$1-$0T$4:$5:$6Z$\"}'
  FileClose $7
  IfErrors eeg_installation_error eeg_installation_ok
  eeg_installation_error:
    MessageBox MB_ICONSTOP "无法记录装机时间，安装无法继续。"
    Abort
  eeg_installation_ok:
  !ifndef BUILD_UNINSTALLER
    WriteRegStr ${EEG_INSTALL_ROOT} "${INSTALL_REGISTRY_KEY}" "EegProductSpec" "${EEG_PRODUCT_SPEC}"
  !endif
!macroend

!macro customUnInstall
  Delete "$INSTDIR\installation.json"
!macroend

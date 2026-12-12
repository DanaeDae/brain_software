!include "nsDialogs.nsh"

; Artwork from MasterGo file 210571195487096, frame 68:194949 at 2x.
!define EEG_SETUP_ART "${__FILEDIR__}"
!addplugindir "${EEG_SETUP_ART}"
!include /CHARSET=UTF8 "${EEG_SETUP_ART}\replacement.nsh"
ManifestDPIAware true
!define MUI_CUSTOMFUNCTION_GUIINIT EegSetupInit

Var eegSetupDpi
Var eegSetupTitleFont
Var eegSetupHeadingFont
Var eegSetupBodyFont
Var eegSetupSmallFont
Var eegSetupControlFont
Var eegSetupBrandImage
Var eegSetupDirectoryBanner
Var eegSetupProgressBanner
Var eegSetupInfoImage
Var eegSetupSuccessImage
Var eegSetupProgressTitle
Var eegSetupProgressPercent

!macro customWelcomePage
  !insertmacro skipPageIfUpdated
  !define MUI_PAGE_CUSTOMFUNCTION_SHOW EegSetupWelcome
  !insertmacro MUI_PAGE_WELCOME

  ; Keep the selected directory as the actual destination.
  !insertmacro skipPageIfUpdated
  !define MUI_PAGE_CUSTOMFUNCTION_SHOW EegSetupDirectory
  !define MUI_PAGE_CUSTOMFUNCTION_LEAVE EegConfirmDirectory
  !insertmacro MUI_PAGE_DIRECTORY
!macroend

!macro customPageAfterChangeDir
  !define MUI_PAGE_CUSTOMFUNCTION_PRE EegBeforeInstall
  ; The next declaration is INSTFILES. Keep the builder's directory preflight.
  !define MUI_PAGE_CUSTOMFUNCTION_SHOW EegSetupProgress
  !define MUI_PAGE_CUSTOMFUNCTION_LEAVE EegSetupProgressDone
!macroend

!macro customFinishPage
  !define MUI_PAGE_CUSTOMFUNCTION_SHOW EegSetupFinish
  !define MUI_PAGE_CUSTOMFUNCTION_LEAVE EegSetupFinishLeave
  !ifndef HIDE_RUN_AFTER_FINISH
    !define MUI_FINISHPAGE_RUN
    !define MUI_FINISHPAGE_RUN_FUNCTION EegSetupStartApp
  !endif
  !insertmacro MUI_PAGE_FINISH
!macroend

; Coordinates are MasterGo pixels at 96 DPI. Let MUI keep its original
; layout on smaller work areas and when high contrast is enabled.
!macro EEG_SETUP_RECT x y w h
  System::Call 'kernel32::MulDiv(i ${x}, i $eegSetupDpi, i 96)i.r10'
  System::Call 'kernel32::MulDiv(i ${y}, i $eegSetupDpi, i 96)i.r11'
  System::Call 'kernel32::MulDiv(i ${w}, i $eegSetupDpi, i 96)i.r12'
  System::Call 'kernel32::MulDiv(i ${h}, i $eegSetupDpi, i 96)i.r13'
!macroend

!macro EEG_SETUP_MOVE control x y w h
  !insertmacro EEG_SETUP_RECT ${x} ${y} ${w} ${h}
  System::Call 'user32::MoveWindow(p ${control}, i r10, i r11, i r12, i r13, i 1)'
!macroend

!macro EEG_SETUP_TEXT control font color
  SendMessage ${control} ${WM_SETFONT} ${font} 1
  SetCtlColors ${control} "${color}" "FFFFFF"
!macroend

!macro EEG_SETUP_LABEL parent x y w h text font color result
  !insertmacro EEG_SETUP_RECT ${x} ${y} ${w} ${h}
  ; WS_EX_TRANSPARENT lets sibling artwork paint before these labels.
  System::Call 'user32::CreateWindowExW(i 0x20, w "STATIC", w "", i 0x50000080, i r10, i r11, i r12, i r13, p ${parent}, p 0, p 0, p 0)p.s'
  Pop ${result}
  SendMessage ${result} ${WM_SETTEXT} 0 "STR:${text}"
  !insertmacro EEG_SETUP_TEXT ${result} ${font} ${color}
!macroend

!macro EEG_SETUP_IMAGE parent x y w h name image
  ; MasterGo artwork is embedded in the EXE and extracted to NSIS' plugin directory.
  ; SS_BITMAP | SS_CENTERIMAGE preserves the control size when the bitmap is set.
  !insertmacro EEG_SETUP_RECT ${x} ${y} ${w} ${h}
  ${If} ${image} P= 0
    File "/oname=$PLUGINSDIR\${name}.bmp" "${EEG_SETUP_ART}\${name}.bmp"
    System::Call 'user32::LoadImageW(p 0, w "$PLUGINSDIR\${name}.bmp", i 0, i r12, i r13, i 0x2010)p.s'
    Pop ${image}
  ${EndIf}
  System::Call 'user32::CreateWindowExW(i 0, w "STATIC", w "", i 0x5000020E, i r10, i r11, i r12, i r13, p ${parent}, p 0, p 0, p 0)p.r9'
  SendMessage $9 ${STM_SETIMAGE} 0 ${image}
  System::Call 'user32::SetWindowPos(p r9, p 1, i 0, i 0, i 0, i 0, i 0x13)'
!macroend

!macro customHeader
  !insertmacro EEG_REPLACEMENT_FUNCTIONS

  Function EegSetupInit
    StrCpy $eegSetupDpi 0
    ${If} ${IsHighContrastModeActive}
      Return
    ${EndIf}

    System::Call 'user32::GetDpiForWindow(p $HWNDPARENT)i.r0'
    ${If} $0 < 96
      StrCpy $0 96
    ${EndIf}
    StrCpy $eegSetupDpi $0

    ; NSIS creates its main window on the primary display.
    System::Call '*(&i4 0, &i4 0, &i4 0, &i4 0)p.r4'
    !insertmacro EEG_SETUP_RECT 0 0 840 520
    StrCpy $5 $R2
    StrCpy $6 $R3
    System::Call 'user32::SystemParametersInfoW(i 0x30, i 0, p r4, i 0)i.r7'
    System::Call '*$4(i.r0, i.r1, i.r2, i.r3)'
    System::Free $4
    IntOp $2 $2 - $0
    IntOp $3 $3 - $1
    ${If} $7 = 0
    ${OrIf} $5 > $2
    ${OrIf} $6 > $3
      StrCpy $eegSetupDpi 0
      Return
    ${EndIf}
    IntOp $2 $2 - $5
    IntOp $3 $3 - $6
    IntOp $2 $2 / 2
    IntOp $3 $3 / 2
    IntOp $0 $0 + $2
    IntOp $1 $1 + $3

    ${If} $LANGUAGE = ${LANG_SIMPCHINESE}
      SendMessage $HWNDPARENT ${WM_SETTEXT} 0 "STR:安装向导"
      InstallerUi::Initialize /NOUNLOAD $eegSetupDpi "关闭"
    ${Else}
      InstallerUi::Initialize /NOUNLOAD $eegSetupDpi "Close"
    ${EndIf}
    System::Call 'user32::MoveWindow(p $HWNDPARENT, i r0, i r1, i r5, i r6, i 1)'

    CreateFont $eegSetupTitleFont "Microsoft YaHei UI" 18 700
    CreateFont $eegSetupHeadingFont "Microsoft YaHei UI" 15 700
    CreateFont $eegSetupBodyFont "Microsoft YaHei UI" 12 400
    CreateFont $eegSetupSmallFont "Microsoft YaHei UI" 10 400
    CreateFont $eegSetupControlFont "Microsoft YaHei UI" 12 700

    InitPluginsDir
    SetCtlColors $HWNDPARENT "" "FFFFFF"
    ; Relocate the normal and full-page placeholders used by the engine.
    GetDlgItem $0 $HWNDPARENT 1018
    !insertmacro EEG_SETUP_MOVE $0 0 52 840 388
    GetDlgItem $0 $HWNDPARENT 1044
    !insertmacro EEG_SETUP_MOVE $0 0 52 840 388
    ; MUI restores the visibility of its chrome when leaving a full-width page.
    ; Its original controls are given zero area because the skin supplies it.
    !insertmacro EEG_SETUP_MOVE $mui.Header.Background 0 0 0 0
    !insertmacro EEG_SETUP_MOVE $mui.Header.Image 0 0 0 0
    !insertmacro EEG_SETUP_MOVE $mui.Header.Text 0 0 0 0
    !insertmacro EEG_SETUP_MOVE $mui.Header.SubText 0 0 0 0
    !insertmacro EEG_SETUP_MOVE $mui.Branding.Background 0 0 0 0
    !insertmacro EEG_SETUP_MOVE $mui.Branding.Text 0 0 0 0
    !insertmacro EEG_SETUP_MOVE $mui.Line.Standard 0 0 0 0
    !insertmacro EEG_SETUP_MOVE $mui.Line.FullWindow 0 0 0 0
    !insertmacro EEG_SETUP_LABEL $HWNDPARENT 0 440 840 1 "" $eegSetupSmallFont E7EAF0 $8
    SetCtlColors $8 "" "E7EAF0"

    SendMessage $mui.Button.Next ${WM_SETFONT} $eegSetupControlFont 1
    SendMessage $mui.Button.Back ${WM_SETFONT} $eegSetupControlFont 1
    SendMessage $mui.Button.Cancel ${WM_SETFONT} $eegSetupControlFont 1
    InstallerUi::Button /NOUNLOAD $mui.Button.Next 1
    InstallerUi::Button /NOUNLOAD $mui.Button.Back 2
    InstallerUi::Button /NOUNLOAD $mui.Button.Cancel 2
    ClearErrors
  FunctionEnd

  Function .onGUIEnd
    ${NSD_FreeBitmap} $eegSetupBrandImage
    ${NSD_FreeBitmap} $eegSetupDirectoryBanner
    ${NSD_FreeBitmap} $eegSetupProgressBanner
    ${NSD_FreeBitmap} $eegSetupInfoImage
    ${NSD_FreeBitmap} $eegSetupSuccessImage
    ${If} $eegSetupDpi <> 0
      System::Call 'gdi32::DeleteObject(p $eegSetupTitleFont)'
      System::Call 'gdi32::DeleteObject(p $eegSetupHeadingFont)'
      System::Call 'gdi32::DeleteObject(p $eegSetupBodyFont)'
      System::Call 'gdi32::DeleteObject(p $eegSetupSmallFont)'
      System::Call 'gdi32::DeleteObject(p $eegSetupControlFont)'
    ${EndIf}
  FunctionEnd

  Function EegSetupWelcome
    ${If} $eegSetupDpi = 0
      Return
    ${EndIf}
    !insertmacro EEG_SETUP_MOVE $mui.WelcomePage 0 52 840 388
    ShowWindow $mui.WelcomePage.Image ${SW_HIDE}
    !insertmacro EEG_SETUP_IMAGE $mui.WelcomePage 0 0 226 388 brand $eegSetupBrandImage
    !insertmacro EEG_SETUP_MOVE $mui.WelcomePage.Title 278 98 520 48
    !insertmacro EEG_SETUP_MOVE $mui.WelcomePage.Text 278 159 520 180
    !insertmacro EEG_SETUP_TEXT $mui.WelcomePage.Title $eegSetupTitleFont 252D3B
    !insertmacro EEG_SETUP_TEXT $mui.WelcomePage.Text $eegSetupBodyFont 252D3B
    !insertmacro EEG_SETUP_MOVE $mui.Button.Next 712 457 104 46
    !insertmacro EEG_SETUP_MOVE $mui.Button.Cancel 592 457 104 46

    ${If} $LANGUAGE = ${LANG_SIMPCHINESE}
      SendMessage $HWNDPARENT ${WM_SETTEXT} 0 "STR:安装向导"
      SendMessage $mui.WelcomePage.Title ${WM_SETTEXT} 0 "STR:欢迎安装"
      SendMessage $mui.WelcomePage.Text ${WM_SETTEXT} 0 "STR:${PRODUCT_NAME}"
      !insertmacro EEG_SETUP_MOVE $mui.WelcomePage.Text 278 159 520 36
      !insertmacro EEG_SETUP_TEXT $mui.WelcomePage.Text $eegSetupHeadingFont 252D3B
      !insertmacro EEG_SETUP_LABEL $mui.WelcomePage 278 199 520 32 "版本 ${VERSION}" $eegSetupSmallFont 697586 $8
      !insertmacro EEG_SETUP_LABEL $mui.WelcomePage 278 253 520 44 "如工作站正在运行，请保存工作并退出后继续。" $eegSetupBodyFont 697586 $8
      SendMessage $mui.Button.Cancel ${WM_SETTEXT} 0 "STR:取消"
      SendMessage $mui.Button.Next ${WM_SETTEXT} 0 "STR:下一步"
    ${EndIf}
  FunctionEnd

  Function EegSetupDirectory
    ${If} $eegExistingDir != ""
      StrCpy $INSTDIR $eegExistingDir
      SendMessage $mui.DirectoryPage.Directory ${WM_SETTEXT} 0 "STR:$eegExistingDir"
      SendMessage $mui.DirectoryPage.Directory ${EM_SETREADONLY} 1 0
      ShowWindow $mui.DirectoryPage.BrowseButton ${SW_HIDE}
      SendMessage $mui.Button.Next ${WM_SETTEXT} 0 "STR:替换安装"
      ${If} $eegSetupDpi = 0
        SendMessage $mui.Header.Text ${WM_SETTEXT} 0 "STR:替换现有安装"
        SendMessage $mui.DirectoryPage.Text ${WM_SETTEXT} 0 "STR:当前：$eegExistingSpec $eegExistingVersion$\r$\n将安装：$eegTargetSpec ${VERSION}"
        StrCpy $eegReplacementShown "1"
      ${EndIf}
    ${EndIf}

    ${If} $eegSetupDpi = 0
      Return
    ${EndIf}
    !insertmacro EEG_SETUP_MOVE $mui.DirectoryPage 0 52 840 388
    SetCtlColors $mui.DirectoryPage "" "FFFFFF"
    ShowWindow $mui.DirectoryPage.DirectoryBox ${SW_HIDE}
    !insertmacro EEG_SETUP_IMAGE $mui.DirectoryPage 0 0 840 126 directory-banner $eegSetupDirectoryBanner
    !insertmacro EEG_SETUP_MOVE $mui.DirectoryPage.Text 38 150 764 45
    !insertmacro EEG_SETUP_TEXT $mui.DirectoryPage.Text $eegSetupControlFont 252D3B
    ${If} $eegExistingDir == ""
      !insertmacro EEG_SETUP_MOVE $mui.DirectoryPage.Directory 38 195 646 46
    ${Else}
      !insertmacro EEG_SETUP_MOVE $mui.DirectoryPage.Directory 38 195 764 46
    ${EndIf}
    SendMessage $mui.DirectoryPage.Directory ${WM_SETFONT} $eegSetupBodyFont 1
    SetCtlColors $mui.DirectoryPage.Directory "4F5969" "F7F8FA"
    InstallerUi::Edit /NOUNLOAD $mui.DirectoryPage.Directory
    !insertmacro EEG_SETUP_MOVE $mui.DirectoryPage.BrowseButton 699 195 103 46
    SendMessage $mui.DirectoryPage.BrowseButton ${WM_SETFONT} $eegSetupControlFont 1
    InstallerUi::Button /NOUNLOAD $mui.DirectoryPage.BrowseButton 2
    !insertmacro EEG_SETUP_MOVE $mui.DirectoryPage.SpaceRequired 38 307 360 32
    !insertmacro EEG_SETUP_MOVE $mui.DirectoryPage.SpaceAvailable 420 307 382 32
    !insertmacro EEG_SETUP_TEXT $mui.DirectoryPage.SpaceRequired $eegSetupSmallFont 697586
    !insertmacro EEG_SETUP_TEXT $mui.DirectoryPage.SpaceAvailable $eegSetupSmallFont 697586
    !insertmacro EEG_SETUP_MOVE $mui.Button.Next 712 457 104 46
    !insertmacro EEG_SETUP_MOVE $mui.Button.Back 592 457 104 46
    !insertmacro EEG_SETUP_MOVE $mui.Button.Cancel 472 457 104 46
    ShowWindow $mui.Button.Back ${SW_SHOW}

    ${If} $eegExistingDir != ""
      Push "替换现有安装"
      Push "安装位置将保持不变。"
      ${If} $LANGUAGE = ${LANG_SIMPCHINESE}
        SendMessage $HWNDPARENT ${WM_SETTEXT} 0 "STR:安装向导"
        SendMessage $mui.Button.Back ${WM_SETTEXT} 0 "STR:上一步"
        SendMessage $mui.Button.Cancel ${WM_SETTEXT} 0 "STR:取消"
      ${EndIf}
      SendMessage $mui.DirectoryPage.Text ${WM_SETTEXT} 0 "STR:安装位置"
      !insertmacro EEG_SETUP_MOVE $mui.DirectoryPage.Text 38 160 764 32
      !insertmacro EEG_SETUP_LABEL $mui.DirectoryPage 38 255 764 32 "当前：$eegExistingSpec $eegExistingVersion" $eegSetupBodyFont 252D3B $8
      !insertmacro EEG_SETUP_LABEL $mui.DirectoryPage 38 287 764 32 "将安装：$eegTargetSpec ${VERSION}" $eegSetupBodyFont 252D3B $8
      ShowWindow $mui.DirectoryPage.SpaceRequired ${SW_HIDE}
      ShowWindow $mui.DirectoryPage.SpaceAvailable ${SW_HIDE}
      StrCpy $eegReplacementShown "1"
    ${ElseIf} $LANGUAGE = ${LANG_SIMPCHINESE}
      SendMessage $HWNDPARENT ${WM_SETTEXT} 0 "STR:安装向导"
      Push "选择安装目录"
      Push "选择程序文件的安装位置。"
      SendMessage $mui.DirectoryPage.Text ${WM_SETTEXT} 0 "STR:安装位置"
      !insertmacro EEG_SETUP_MOVE $mui.DirectoryPage.Text 38 160 764 32
      SendMessage $mui.DirectoryPage.BrowseButton ${WM_SETTEXT} 0 "STR:浏览..."
      SendMessage $mui.Button.Back ${WM_SETTEXT} 0 "STR:上一步"
      SendMessage $mui.Button.Cancel ${WM_SETTEXT} 0 "STR:取消"
      !insertmacro EEG_SETUP_IMAGE $mui.DirectoryPage 38 263 20 20 info $eegSetupInfoImage
      !insertmacro EEG_SETUP_LABEL $mui.DirectoryPage 66 261 730 36 "检查记录保存在独立的数据目录中。" $eegSetupBodyFont 697586 $8
      SendMessage $mui.Button.Next ${WM_SETTEXT} 0 "STR:安装"
    ${Else}
      Push "$(MUI_TEXT_DIRECTORY_TITLE)"
      Push "$(MUI_TEXT_DIRECTORY_SUBTITLE)"
    ${EndIf}
    StrCpy $7 $mui.DirectoryPage
    Call EegSetupBannerText
  FunctionEnd

  Function EegSetupProgress
    ${If} $eegSetupDpi = 0
      Return
    ${EndIf}
    InstallerUi::AllowClose /NOUNLOAD 0
    !insertmacro EEG_SETUP_MOVE $mui.InstFilesPage 0 52 840 388
    SetCtlColors $mui.InstFilesPage "" "FFFFFF"
    !insertmacro EEG_SETUP_IMAGE $mui.InstFilesPage 0 0 840 126 progress-banner $eegSetupProgressBanner
    !insertmacro EEG_SETUP_MOVE $mui.InstFilesPage.Text 38 160 764 40
    !insertmacro EEG_SETUP_TEXT $mui.InstFilesPage.Text $eegSetupBodyFont 252D3B
    ShowWindow $mui.InstFilesPage.Text ${SW_HIDE}
    !insertmacro EEG_SETUP_MOVE $mui.InstFilesPage.ProgressBar 38 208 764 10
    !insertmacro EEG_SETUP_LABEL $mui.InstFilesPage 746 160 56 40 "0%" $eegSetupHeadingFont 2A6EE9 $eegSetupProgressPercent
    System::Call 'user32::GetWindowLongW(p $eegSetupProgressPercent, i -16)i.r0'
    IntOp $0 $0 | 2 ; SS_RIGHT
    System::Call 'user32::SetWindowLongW(p $eegSetupProgressPercent, i -16, i r0)'
    InstallerUi::Progress /NOUNLOAD $mui.InstFilesPage.ProgressBar $eegSetupProgressPercent
    !insertmacro EEG_SETUP_MOVE $mui.Button.Next 726 457 90 46
    !insertmacro EEG_SETUP_MOVE $mui.Button.Back 620 457 90 46
    !insertmacro EEG_SETUP_MOVE $mui.Button.Cancel 530 457 74 46
    ShowWindow $mui.Button.Back ${SW_SHOW}

    ${If} $LANGUAGE = ${LANG_SIMPCHINESE}
      SendMessage $HWNDPARENT ${WM_SETTEXT} 0 "STR:安装向导"
      Push "正在安装"
      Push "${PRODUCT_NAME}"
      SendMessage $mui.Button.Back ${WM_SETTEXT} 0 "STR:上一步"
      SendMessage $mui.Button.Cancel ${WM_SETTEXT} 0 "STR:取消"
      SendMessage $mui.Button.Next ${WM_SETTEXT} 0 "STR:下一步"
    ${Else}
      Push "$(MUI_TEXT_INSTALLING_TITLE)"
      Push "$(MUI_TEXT_INSTALLING_SUBTITLE)"
    ${EndIf}
    StrCpy $7 $mui.InstFilesPage
    Call EegSetupBannerText
    StrCpy $eegSetupProgressTitle $4
  FunctionEnd

  Function EegSetupProgressDone
    ${If} $eegSetupDpi = 0
      Return
    ${EndIf}
    InstallerUi::AllowClose /NOUNLOAD 1
    IfAbort 0 done
      InstallerUi::Complete /NOUNLOAD $mui.InstFilesPage.ProgressBar 0
      ShowWindow $mui.InstFilesPage.ProgressBar ${SW_HIDE}
      ShowWindow $eegSetupProgressPercent ${SW_HIDE}
      ShowWindow $mui.Button.Next ${SW_HIDE}
      ShowWindow $mui.Button.Back ${SW_HIDE}
      ${If} $LANGUAGE = ${LANG_SIMPCHINESE}
        SendMessage $eegSetupProgressTitle ${WM_SETTEXT} 0 "STR:安装失败"
        !insertmacro EEG_SETUP_LABEL $mui.InstFilesPage 38 160 696 40 "安装未完成" $eegSetupHeadingFont 252D3B $0
        !insertmacro EEG_SETUP_LABEL $mui.InstFilesPage 38 237 764 36 "请关闭安装向导后重试。" $eegSetupBodyFont 697586 $0
      ${Else}
        SendMessage $eegSetupProgressTitle ${WM_SETTEXT} 0 "STR:$(MUI_TEXT_ABORT_TITLE)"
        ShowWindow $mui.InstFilesPage.Text ${SW_SHOW}
      ${EndIf}
      Return
    done:
      InstallerUi::Complete /NOUNLOAD $mui.InstFilesPage.ProgressBar 1
  FunctionEnd

  Function EegSetupFinish
    ${If} $eegSetupDpi = 0
      Return
    ${EndIf}
    !insertmacro EEG_SETUP_MOVE $mui.FinishPage 0 52 840 388
    ShowWindow $mui.FinishPage.Image ${SW_HIDE}
    !insertmacro EEG_SETUP_IMAGE $mui.FinishPage 0 0 226 388 brand $eegSetupBrandImage
    !insertmacro EEG_SETUP_IMAGE $mui.FinishPage 278 85 57 57 success $eegSetupSuccessImage
    !insertmacro EEG_SETUP_MOVE $mui.FinishPage.Title 278 159 520 48
    !insertmacro EEG_SETUP_TEXT $mui.FinishPage.Title $eegSetupTitleFont 252D3B
    !insertmacro EEG_SETUP_MOVE $mui.FinishPage.Text 278 215 520 54
    !insertmacro EEG_SETUP_TEXT $mui.FinishPage.Text $eegSetupBodyFont 697586
    !insertmacro EEG_SETUP_MOVE $mui.Button.Next 712 457 104 46
    ShowWindow $mui.Button.Back ${SW_HIDE}
    ShowWindow $mui.Button.Cancel ${SW_HIDE}

    ${If} ${RebootFlag}
      InstallerUi::Finish /NOUNLOAD $mui.FinishPage.RebootNow
      !insertmacro EEG_SETUP_MOVE $mui.FinishPage.RebootNow 278 284 520 32
      !insertmacro EEG_SETUP_MOVE $mui.FinishPage.RebootLater 278 321 520 32
      SendMessage $mui.FinishPage.RebootNow ${WM_SETFONT} $eegSetupBodyFont 1
      SendMessage $mui.FinishPage.RebootLater ${WM_SETFONT} $eegSetupBodyFont 1
    ${Else}
      !ifndef HIDE_RUN_AFTER_FINISH
        InstallerUi::Finish /NOUNLOAD $mui.FinishPage.Run
        !insertmacro EEG_SETUP_MOVE $mui.FinishPage.Run 278 269 244 28
        SendMessage $mui.FinishPage.Run ${WM_SETFONT} $eegSetupBodyFont 1
        InstallerUi::Button /NOUNLOAD $mui.FinishPage.Run 3
      !else
        InstallerUi::Finish /NOUNLOAD 0
      !endif
    ${EndIf}

    ${If} $LANGUAGE = ${LANG_SIMPCHINESE}
      SendMessage $HWNDPARENT ${WM_SETTEXT} 0 "STR:安装向导"
      SendMessage $mui.Button.Next ${WM_SETTEXT} 0 "STR:完成"
      ${Unless} ${RebootFlag}
        SendMessage $mui.FinishPage.Title ${WM_SETTEXT} 0 "STR:安装完成"
        SendMessage $mui.FinishPage.Text ${WM_SETTEXT} 0 "STR:已安装 ${PRODUCT_NAME} ${VERSION}。"
        !ifndef HIDE_RUN_AFTER_FINISH
          SendMessage $mui.FinishPage.Run ${WM_SETTEXT} 0 "STR:启动脑电工作站"
        !endif
      ${EndUnless}
    ${EndIf}
  FunctionEnd

  Function EegSetupFinishLeave
    ; MUI runs the checked launch action after this callback.
    HideWindow
  FunctionEnd

  ; Keep both live text labels above the decorative banner.
  Function EegSetupBannerText
    Pop $6
    Pop $5
    !insertmacro EEG_SETUP_LABEL $7 113 24 432 44 "$5" $eegSetupTitleFont 252D3B $8
    SetCtlColors $8 "252D3B" "transparent"
    StrCpy $4 $8
    !insertmacro EEG_SETUP_LABEL $7 113 70 432 44 "$6" $eegSetupBodyFont 697586 $8
    SetCtlColors $8 "697586" "transparent"
  FunctionEnd

  !ifndef HIDE_RUN_AFTER_FINISH
    Function EegSetupStartApp
      ; Same shell-user launch and upgrade argument as the builder's finish page.
      ${If} ${isUpdated}
        StrCpy $1 "--updated"
      ${Else}
        StrCpy $1 ""
      ${EndIf}
      ${StdUtils.ExecShellAsUser} $0 "$launchLink" "open" "$1"
      ${If} $0 == "ok"
      ${OrIf} $0 == "fallback"
        Return
      ${EndIf}
      ${If} $LANGUAGE = ${LANG_SIMPCHINESE}
        MessageBox MB_OK|MB_ICONINFORMATION|MB_TOPMOST "安装已完成。请从开始菜单启动脑电工作站。" /SD IDOK
      ${Else}
        MessageBox MB_OK|MB_ICONINFORMATION|MB_TOPMOST "Installation is complete. Open the workstation from the Start menu." /SD IDOK
      ${EndIf}
    FunctionEnd
  !endif
!macroend

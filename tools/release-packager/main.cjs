const { app, BrowserWindow, dialog, ipcMain, shell } = require('electron')
const path = require('node:path')
const { pathToFileURL } = require('node:url')
const { findProject, prepareBuildJob, readProject, readBranchProject, runBuildJob } = require('./build-job.cjs')
const { listBranches } = require('./git-source.cjs')
const artifactNames = require('./install-artifact.mjs')

const renderer = path.join(__dirname, 'ui', 'index.html')
const projects = new Map()
let win
let outputDirectory
let buildInProgress = false

async function addProject(project) {
  if (!project) return null
  const entry = { ...await listBranches(project.directory), selected: project }
  projects.set(project.directory, entry)
  return projectState(entry)
}

function projectState({ selected, branches, head }) {
  return { ...selected, branches, head }
}

function handle(name, action) {
  ipcMain.handle(`packager:${name}`, (event, ...args) => {
    if (event.senderFrame?.url !== pathToFileURL(renderer).href || event.sender !== win?.webContents) {
      throw new Error('无法验证打包窗口。')
    }
    return action(...args)
  })
}

async function pickFolder(title, defaultPath) {
  if (buildInProgress) return null
  const result = await dialog.showOpenDialog(win, {
    title, defaultPath, properties: ['openDirectory', 'createDirectory'],
  })
  return result.canceled ? null : result.filePaths[0]
}

function update(message) {
  win?.webContents.send('packager:update', message)
}

async function chooseBranch(directory, ref) {
  if (buildInProgress) throw new Error('正在打包，请等待当前任务结束。')
  const project = projects.get(directory)
  if (!project) throw new Error('请先选择项目目录。')
  const branch = project.branches.find(item => item.ref === ref)
  if (ref !== '' && !branch) throw new Error('请选择有效的 Git 分支。')
  const selected = branch ? await readBranchProject(directory, branch) : readProject(directory)
  if (buildInProgress || projects.get(directory) !== project) {
    throw new Error('项目状态已变更，请重新选择 Git 分支。')
  }
  project.selected = selected
  return selected
}

function build(projectDirectory, ref, target, options) {
  if (buildInProgress) throw new Error('正在打包，请等待当前任务结束。')
  const selected = projects.get(projectDirectory)?.selected
  if ((selected?.branch?.ref ?? '') !== ref) throw new Error('请重新选择要打包的 Git 分支。')
  const job = prepareBuildJob({
    platform: process.platform, arch: process.arch, target, projectDirectory,
    selected, outputDirectory, options,
    env: process.env, getHome: () => app.getPath('home'), artifactNames,
  })
  if (job.message) return job
  buildInProgress = true
  void runBuildJob(job, update, () => { buildInProgress = false })
  return { started: true }
}

if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance', () => {
    if (win?.isMinimized()) win.restore()
    win?.focus()
  })
  app.whenReady().then(async () => {
    await addProject(findProject(process.cwd()) ?? findProject(__dirname))
    outputDirectory = app.getPath('downloads')
    handle('state', () => ({ projects: [...projects.values()].map(projectState), platform: process.platform, outputDirectory }))
    handle('choose-project', async () => {
      const directory = await pickFolder('选择项目目录')
      if (!directory) return null
      return addProject(readProject(directory))
    })
    handle('choose-branch', chooseBranch)
    handle('choose-output', async () => {
      const directory = await pickFolder('选择输出目录', outputDirectory)
      if (directory) outputDirectory = directory
      return directory
    })
    handle('start', build)
    handle('open-output', async () => {
      const error = await shell.openPath(outputDirectory)
      if (error) throw new Error(error)
    })

    win = new BrowserWindow({
      title: '脑电工作站打包工具', width: 790, height: 700, minWidth: 500, minHeight: 550,
      autoHideMenuBar: true,
      webPreferences: { preload: path.join(__dirname, 'preload.cjs'), contextIsolation: true, sandbox: true, nodeIntegration: false },
    })
    win.on('close', event => {
      if (!buildInProgress) return
      event.preventDefault()
      dialog.showMessageBox(win, { type: 'info', message: '正在打包，请等待任务结束后再关闭。' })
    })
    win.webContents.on('will-navigate', event => event.preventDefault())
    win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
    return win.loadFile(renderer)
  }).catch(error => {
    dialog.showErrorBox('打包工具启动失败', error.message)
    app.quit()
  })
  app.on('window-all-closed', () => app.quit())
}

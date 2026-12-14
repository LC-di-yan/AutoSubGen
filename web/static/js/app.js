/* ── VideoSubtitle Frontend ────────────────────────────────────────────── */

const DOM = {
  uploadZone:    document.getElementById('uploadZone'),
  fileInput:     document.getElementById('fileInput'),
  filePrompt:    document.getElementById('filePrompt'),
  selectedFile:  document.getElementById('selectedFile'),
  settings:      document.getElementById('settingsSection'),
  startBtn:      document.getElementById('startBtn'),
  modelSelect:    document.getElementById('modelSelect'),
  languageSelect:  document.getElementById('languageSelect'),
  translateSelect: document.getElementById('translateSelect'),
  // Style
  styleSection:  document.getElementById('styleSection'),
  styleToggle:   document.getElementById('styleToggle'),
  styleBody:     document.getElementById('styleBody'),
  fontSelect:    document.getElementById('fontSelect'),
  boldToggle:    document.getElementById('boldToggle'),
  sizeSlider:    document.getElementById('sizeSlider'),
  sizeLabel:     document.getElementById('sizeLabel'),
  primaryColor:  document.getElementById('primaryColor'),
  primaryColorLabel: document.getElementById('primaryColorLabel'),
  outlineColor:  document.getElementById('outlineColor'),
  outlineColorLabel: document.getElementById('outlineColorLabel'),
  outlineWidth:  document.getElementById('outlineWidth'),
  // Progress/Result
  progress:      document.getElementById('progressSection'),
  progressStep:  document.getElementById('progressStep'),
  progressPct:   document.getElementById('progressPct'),
  progressFill:  document.getElementById('progressFill'),
  progressInfo:  document.getElementById('progressInfo'),
  result:        document.getElementById('resultSection'),
  resultVideo:   document.getElementById('resultVideo'),
  resultMeta:    document.getElementById('resultMeta'),
  downloadBtn:   document.getElementById('downloadBtn'),
  newBtn:        document.getElementById('newBtn'),
  retryBtn:      document.getElementById('retryBtn'),
  error:         document.getElementById('errorSection'),
  errorMsg:      document.getElementById('errorMsg'),
  errorTitle:    document.getElementById('errorTitle'),
  leaveTaskBtn:  document.getElementById('leaveTaskBtn'),
  progressTrack: document.getElementById('progressTrack'),
  pulseDots:     document.getElementById('pulseDots'),
};

// 仅从 ready 发起 POST。查询中断时保留 taskId，恢复操作不会重复上传。
let phase = 'idle';
let currentFile = null;
let currentTaskId = null;
let generation = 0;
let pollTimer = null;
let queryController = null;
const extensions = new Set(DOM.fileInput.accept.split(','));

function render(next) {
  phase = next;
  const busy = next === 'uploading' || next === 'polling';
  const locked = busy || next === 'paused';
  DOM.fileInput.disabled = DOM.uploadZone.disabled = locked;
  DOM.startBtn.disabled = next !== 'ready';
  DOM.startBtn.textContent = next === 'uploading' ? '上传中…' : '开始处理';
  DOM.settings.style.display = DOM.styleSection.style.display = next === 'ready' ? 'block' : 'none';
  DOM.progress.style.display = busy ? 'block' : 'none';
  DOM.pulseDots.style.display = busy ? 'flex' : 'none';
  DOM.result.style.display = next === 'done' ? 'block' : 'none';
  DOM.error.style.display = next === 'error' || next === 'paused' ? 'block' : 'none';
  DOM.leaveTaskBtn.hidden = next !== 'paused';
}

function clearTask() {
  generation++;
  clearTimeout(pollTimer);
  pollTimer = null;
  if (queryController) queryController.abort();
  queryController = null;
  currentTaskId = null;
  if (DOM.resultVideo.hasAttribute('src')) {
    DOM.resultVideo.removeAttribute('src');
    DOM.resultVideo.load();
  }
  DOM.downloadBtn.removeAttribute('href');
  DOM.resultMeta.replaceChildren();
}

function selectFile(file) {
  if (DOM.uploadZone.disabled || !file) return;
  clearTask();
  if (!extensions.has(file.name.slice(file.name.lastIndexOf('.')).toLowerCase())) {
    currentFile = null;
    displayFilename();
    showError('不支持的文件格式', '请选择支持的视频文件，文件类型见上传区域说明。');
    return;
  }
  currentFile = file;
  displayFilename();
  render('ready');
}

function displayFilename() {
  DOM.fileInput.value = ''; // 重新选择同一文件也能触发 change。
  DOM.filePrompt.hidden = Boolean(currentFile);
  DOM.selectedFile.hidden = !currentFile;
  DOM.selectedFile.textContent = currentFile ? currentFile.name : '';
  DOM.uploadZone.classList.toggle('file-selected', Boolean(currentFile));
  DOM.uploadZone.setAttribute('aria-label', currentFile ? '更换视频：' + currentFile.name : '选择视频文件');
}

DOM.uploadZone.addEventListener('click', () => {
  if (!DOM.uploadZone.disabled) DOM.fileInput.click();
});
DOM.fileInput.addEventListener('change', () => selectFile(DOM.fileInput.files[0]));
// 在忙态也要拦截默认文件导航，不让拖放中断当前页面。
document.addEventListener('dragover', e => e.preventDefault());
document.addEventListener('drop', e => e.preventDefault());
DOM.uploadZone.addEventListener('dragover', e => {
  e.preventDefault();
  if (!DOM.uploadZone.disabled) DOM.uploadZone.classList.add('dragover');
});
DOM.uploadZone.addEventListener('dragleave', () => DOM.uploadZone.classList.remove('dragover'));
DOM.uploadZone.addEventListener('drop', e => {
  e.preventDefault();
  DOM.uploadZone.classList.remove('dragover');
  selectFile(e.dataTransfer.files[0]);
});

DOM.startBtn.addEventListener('click', startProcessing);
DOM.newBtn.addEventListener('click', resetAll);
DOM.leaveTaskBtn.addEventListener('click', resetAll);
DOM.retryBtn.addEventListener('click', () => {
  if (phase === 'paused' && currentTaskId) {
    render('polling');
    pollStatus(currentTaskId, generation);
  } else if (currentFile) {
    clearTask();
    render('ready');
    DOM.startBtn.focus();
  } else {
    resetAll();
    DOM.fileInput.click();
  }
});

function toggleStyle(open) {
  DOM.styleBody.hidden = !open;
  DOM.styleBody.classList.toggle('open', open);
  DOM.styleToggle.classList.toggle('collapsed', !open);
  DOM.styleToggle.setAttribute('aria-expanded', String(open));
}
DOM.styleToggle.addEventListener('click', () => toggleStyle(DOM.styleBody.hidden));
DOM.boldToggle.addEventListener('click', () => {
  const bold = DOM.boldToggle.classList.toggle('active');
  DOM.boldToggle.setAttribute('aria-pressed', String(bold));
});

// Size slider
DOM.sizeSlider.addEventListener('input', () => {
  const val = parseInt(DOM.sizeSlider.value);
  DOM.sizeLabel.textContent = SIZE_LABELS[val] || '中';
  DOM.sizeSlider.setAttribute('aria-valuetext', DOM.sizeLabel.textContent);
});

// Color pickers
DOM.primaryColor.addEventListener('input', () => {
  DOM.primaryColorLabel.textContent = colorName(DOM.primaryColor.value);
});
DOM.outlineColor.addEventListener('input', () => {
  DOM.outlineColorLabel.textContent = colorName(DOM.outlineColor.value);
});

const SIZE_LABELS = { 1: '极小', 2: '小', 3: '中', 4: '大', 5: '极大' };
const SIZE_RATIOS = { 1: 0.015, 2: 0.020, 3: 0.025, 4: 0.032, 5: 0.040 };

function colorName(hex) {
  const map = {
    '#ffffff': '白色', '#000000': '黑色', '#ff0000': '红色',
    '#00ff00': '绿色', '#0000ff': '蓝色', '#ffff00': '黄色',
    '#ff8800': '橙色', '#ff00ff': '紫色', '#00ffff': '青色',
  };
  return map[hex.toLowerCase()] || hex;
}

function getStyleOptions() {
  return {
    font_name: DOM.fontSelect.value,
    bold: DOM.boldToggle.classList.contains('active'),
    font_size_ratio: SIZE_RATIOS[parseInt(DOM.sizeSlider.value)] || 0.025,
    primary_color: DOM.primaryColor.value,
    outline_color: DOM.outlineColor.value,
    outline_width: parseInt(DOM.outlineWidth.value),
  };
}

async function httpDetail(response, fallback) {
  let detail;
  try {
    detail = (await response.json()).detail;
  } catch { /* 非 JSON 错误页使用状态码。 */ }
  if (Array.isArray(detail)) detail = detail.map(item => item?.msg).filter(Boolean).join('；');
  return typeof detail === 'string' && detail ? detail : fallback + '（HTTP ' + response.status + '）';
}

async function startProcessing() {
  if (phase !== 'ready' || !currentFile) return;
  const token = ++generation;
  render('uploading');
  updateProgress({step: '正在上传…', progress: 0});

  try {
    const form = new FormData();
    form.append('file', currentFile);
    form.append('model', DOM.modelSelect.value);
    if (DOM.languageSelect.value) form.append('language', DOM.languageSelect.value);
    if (DOM.translateSelect.value) form.append('translate_to', DOM.translateSelect.value);
    form.append('style', JSON.stringify(getStyleOptions()));

    const response = await fetch('/api/upload', {method: 'POST', body: form});
    if (!response.ok) {
      const detail = await httpDetail(response, '上传失败');
      if (token === generation) showError('上传失败', detail);
      return;
    }
    const data = await response.json();
    if (token !== generation) return;
    if (typeof data.task_id !== 'string' || !data.task_id) throw new Error();
    currentTaskId = data.task_id;
    render('polling');
    updateProgress({step: '等待处理', progress: 0});
    pollStatus(currentTaskId, token);
  } catch {
    if (token === generation) {
      showError('未收到上传确认', '无法确认服务是否已接受视频。请检查连接和输出目录，再决定是否重新上传。');
    }
  }
}

async function pollStatus(taskId, token) {
  const current = () => generation === token && currentTaskId === taskId && phase === 'polling';
  if (!current() || queryController) return;
  const controller = new AbortController();
  queryController = controller;
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch('/api/tasks/' + encodeURIComponent(taskId), {signal: controller.signal, cache: 'no-store'});
    if (!response.ok) {
      const detail = await httpDetail(response, '无法查询任务');
      if (!current()) return;
      if (response.status === 404) {
        showError('任务记录不存在', detail + '。如果任务已经完成，视频可能仍保存在输出目录中。');
      } else {
        showError('查询已暂停', detail + '。继续查询不会重新上传视频。', true);
      }
      return;
    }
    const data = await response.json();
    if (!current()) return;
    if (data.status === 'completed' && data.output_filename) {
      showResult(data);
    } else if (data.status === 'failed') {
      showError('处理失败', data.error || '请检查输入文件及服务配置后重试。');
    } else if (data.status === 'pending' || data.status === 'processing') {
      updateProgress(data);
      // 仅当本次响应返回后才安排下一次，慢查询不会相互覆盖。
      pollTimer = setTimeout(() => pollStatus(taskId, token), 800);
    } else {
      showError('查询已暂停', '状态数据不完整，请继续查询此任务。', true);
    }
  } catch {
    if (current()) showError('查询已暂停', '暂时无法连接服务。任务可能仍在运行，恢复连接后可继续查询，无需重新上传。', true);
  } finally {
    clearTimeout(timeout);
    if (queryController === controller) queryController = null;
  }
}

function updateProgress(data) {
  const percent = Math.min(100, Math.max(0, Math.round(Number(data.progress) || 0)));
  const step = data.step || '处理中…';
  if (DOM.progressStep.textContent !== step) DOM.progressStep.textContent = step;
  DOM.progressPct.textContent = percent + '%';
  DOM.progressFill.style.width = percent + '%';
  DOM.progressTrack.setAttribute('aria-valuenow', String(percent));
  const info = [];
  if (data.video_duration) info.push('时长 ' + formatDuration(data.video_duration));
  if (data.language) info.push('语言 ' + data.language);
  if (data.subtitle_count) info.push(data.subtitle_count + ' 条字幕');
  DOM.progressInfo.textContent = info.join(' · ');
}

function showResult(data) {
  const url = '/api/download/' + encodeURIComponent(data.output_filename);
  DOM.resultVideo.src = DOM.downloadBtn.href = url;
  document.querySelector('.result-badge').textContent = data.translate_lang
    ? '处理完成 · 已翻译为 ' + data.translate_lang : '处理完成';
  const fields = [
    ['时长', formatDuration(data.video_duration)], ['分辨率', data.video_resolution || '-'],
    ['语言', data.language || '-'], ['字幕', (data.subtitle_count || 0) + ' 条'],
    ['模型', data.model_used || '-'],
  ];
  if (data.translate_lang) fields.push(['翻译', data.translate_lang]);
  DOM.resultMeta.replaceChildren(...fields.map(([label, value]) => {
    const field = document.createElement('span');
    const strong = document.createElement('strong');
    strong.textContent = value;
    field.append(label + ' ', strong);
    return field;
  }));
  render('done');
  DOM.downloadBtn.focus();
}

function showError(title, message, resume = false) {
  DOM.errorTitle.textContent = title;
  DOM.errorMsg.textContent = message;
  DOM.retryBtn.textContent = resume ? '继续查询' : currentFile ? '返回设置' : '选择视频';
  render(resume ? 'paused' : 'error');
  DOM.retryBtn.focus();
}

function resetAll() {
  clearTask();
  currentFile = null;
  displayFilename();
  toggleStyle(false);
  render('idle');
  DOM.uploadZone.focus();
}

/* ── Helpers ────────────────────────────────────────────────────────────── */

function formatDuration(sec) {
  if (!sec) return '-';
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  if (h > 0) return `${h}h${m}m${s}s`;
  if (m > 0) return `${m}m${s}s`;
  return `${s}s`;
}

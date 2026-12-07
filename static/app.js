/* LiveAtlas campus exporter - front-end (LiveAtlas style) */
(() => {
  const $ = (id) => document.getElementById(id);
  const CFG = window.__CFG__ || {};
  // Works both at / and under the /export/ sub-path used on map.sitmc.club
  const BASE_URL = location.pathname.replace(/[^/]*$/, '');

  const state = {
    world: null,
    worldId: null,
    task: null,
    poll: null,
    tool: 'rect',
    polygon: [],
    draft: null,
    dragging: false,
    panning: null,
    vertexDrag: null,
    image: null,
    zoom: 1,
    view: { scale: 1, ox: 0, oy: 0 },
  };

  const canvas = $('canvas');
  const ctx = canvas.getContext('2d');

  // ---------------------------------------------------------------- config
  function describeClient(client) {
    if (!client || !client.exists) return '原版资源：缺失（运行 dev/make_client_jar.py）';
    return `原版资源：Minecraft ${client.version} · ${(client.bytes / 1048576).toFixed(1)} MB`;
  }

  async function loadConfig() {
    $('chipClient').textContent = describeClient(CFG.client);
    $('chipClient').title = CFG.client ? CFG.client.path : '';
    if (CFG.support) $('chipSupport').textContent = `支持存档：${CFG.support.saveVersions}`;
    try {
      const response = await fetch(BASE_URL + 'api/config');
      if (!response.ok) return;
      const config = await response.json();
      $('chipClient').textContent = describeClient(config.client);
      if (config.support) $('chipSupport').textContent = `支持存档：${config.support.saveVersions}`;
    } catch (error) {
      console.error(error);
    }
  }

  // ---------------------------------------------------------------- canvas geometry
  function bounds() {
    return state.world ? state.world.bounds : [0, 0, 1, 1];
  }

  function fit() {
    if (!state.image) return;
    const wrap = $('canvasWrap').getBoundingClientRect();
    const scale = Math.min(wrap.width / state.image.width, wrap.height / state.image.height) * 0.96 * state.zoom;
    state.view.scale = scale;
    state.view.ox = (wrap.width - state.image.width * scale) / 2;
    state.view.oy = (wrap.height - state.image.height * scale) / 2;
    draw();
  }

  function resize() {
    const wrap = $('canvasWrap').getBoundingClientRect();
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.max(1, Math.round(wrap.width * ratio));
    canvas.height = Math.max(1, Math.round(wrap.height * ratio));
    canvas.style.width = wrap.width + 'px';
    canvas.style.height = wrap.height + 'px';
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    fit();
  }

  function worldToScreen(x, z) {
    const [x0, z0] = bounds();
    const { scale, ox, oy } = state.view;
    return [ox + ((x - x0) / state.world.width) * state.image.width * scale,
      oy + ((z - z0) / state.world.depth) * state.image.height * scale];
  }

  function screenToWorld(px, py) {
    const { scale, ox, oy } = state.view;
    const [x0, z0] = bounds();
    return [x0 + ((px - ox) / (state.image.width * scale)) * state.world.width,
      z0 + ((py - oy) / (state.image.height * scale)) * state.world.depth];
  }

  function draw() {
    const wrap = $('canvasWrap').getBoundingClientRect();
    ctx.clearRect(0, 0, wrap.width, wrap.height);
    if (!state.image) return;
    const { scale, ox, oy } = state.view;
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(state.image, ox, oy, state.image.width * scale, state.image.height * scale);
    ctx.strokeStyle = 'rgba(255,255,255,.14)';
    ctx.strokeRect(ox, oy, state.image.width * scale, state.image.height * scale);

    const polygon = state.draft || state.polygon;
    if (polygon.length) {
      ctx.beginPath();
      polygon.forEach(([x, z], index) => {
        const [sx, sy] = worldToScreen(x, z);
        if (index === 0) ctx.moveTo(sx, sy); else ctx.lineTo(sx, sy);
      });
      ctx.closePath();
      ctx.fillStyle = 'rgba(255, 255, 255, .12)';
      ctx.fill();
      ctx.strokeStyle = '#bdbdbd';
      ctx.lineWidth = 1.5;
      ctx.stroke();
      polygon.forEach(([x, z]) => {
        const [sx, sy] = worldToScreen(x, z);
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(sx - 3, sy - 3, 6, 6);
      });
    }
  }

  // ---------------------------------------------------------------- upload
  async function upload() {
    const file = $('file').files[0];
    if (!file) {
      $('uploadInfo').textContent = '先选择一个世界 ZIP。';
      return;
    }
    $('btnUpload').disabled = true;
    $('uploadInfo').textContent = '上传中…';
    const body = new FormData();
    body.append('file', file);
    try {
      const response = await fetch(BASE_URL + 'api/upload', { method: 'POST', body });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || '上传失败');
      state.worldId = payload.worldId;
      watchTask(payload.task, handleSurvey);
    } catch (error) {
      $('uploadInfo').textContent = '上传失败：' + error.message;
      $('btnUpload').disabled = false;
    }
  }

  function handleSurvey(result) {
    state.world = { ...result, bounds: result.bounds, width: result.width, depth: result.depth };
    const [x0, z0, x1, z1] = result.bounds;
    $('worldInfo').textContent =
      `${result.width}×${result.depth}（X ${x0}..${x1}，Z ${z0}..${z1}）· ${result.chunks} 区块`;
    $('uploadInfo').textContent = `已载入 ${result.file}`;
    $('btnUpload').disabled = false;
    $('btnAll').disabled = false;
    $('btnBuild').disabled = false;
    if (result.suggestedHeight) {
      $('yMin').value = result.suggestedHeight[0];
      $('yMax').value = result.suggestedHeight[1];
    }

    const image = new Image();
    image.onload = () => {
      state.image = image;
      canvas.hidden = false;
      $('canvasEmpty').hidden = true;
      $('canvasEmpty').style.display = 'none';
      $('canvasHint').hidden = false;
      resize();
      const padX = result.width * 0.1;
      const padZ = result.depth * 0.1;
      state.polygon = [
        [x0 + padX, z0 + padZ],
        [x1 - padX, z0 + padZ],
        [x1 - padX, z1 - padZ],
        [x0 + padX, z1 - padZ],
      ].map(([x, z]) => [Math.round(x), Math.round(z)]);
      draw();
      updateSelectionInfo();
    };
    image.src = BASE_URL + result.image + '?t=' + Date.now();
  }

  // ---------------------------------------------------------------- selection
  function updateSelectionInfo() {
    if (!state.polygon.length) {
      $('sizeInfo').textContent = '';
      return;
    }
    const xs = state.polygon.map((p) => p[0]);
    const zs = state.polygon.map((p) => p[1]);
    const width = Math.max(...xs) - Math.min(...xs);
    const depth = Math.max(...zs) - Math.min(...zs);
    const area = Math.abs(state.polygon.reduce((sum, point, index) => {
      const next = state.polygon[(index + 1) % state.polygon.length];
      return sum + point[0] * next[1] - next[0] * point[1];
    }, 0)) / 2;
    $('sizeInfo').textContent =
      `选区 ${width}×${depth}，面积 ${Math.round(area).toLocaleString()} 格²` +
      (width * depth > 2000 * 2000 ? '（偏大，转换会很久）' : '');
  }

  // ---------------------------------------------------------------- pointer
  // Left button draws (rectangle / polygon points) and drags a vertex handle.
  // Right or middle button pans the canvas. Wheel zooms.
  const HANDLE_RADIUS = 10;

  function vertexAt(px, py) {
    if (!state.world || !state.image) return -1;
    for (let index = 0; index < state.polygon.length; index++) {
      const [sx, sy] = worldToScreen(state.polygon[index][0], state.polygon[index][1]);
      if (Math.hypot(sx - px, sy - py) <= HANDLE_RADIUS) return index;
    }
    return -1;
  }

  function setCursor(value) {
    if (canvas.style.cursor !== value) canvas.style.cursor = value;
  }

  canvas.addEventListener('contextmenu', (event) => event.preventDefault());

  canvas.addEventListener('pointerdown', (event) => {
    if (!state.world || !state.image) return;
    try {
      canvas.setPointerCapture(event.pointerId);
    } catch (error) {
      // synthetic events (tests) have no capture target
    }
    const [px, py] = localPoint(event);
    const [wx, wz] = screenToWorld(px, py);

    if (event.button === 2 || event.button === 1 || state.tool === 'pan') {
      state.panning = { px, py, ox: state.view.ox, oy: state.view.oy };
      setCursor('grabbing');
      return;
    }
    if (event.button !== 0) return;

    const vertex = vertexAt(px, py);
    if (vertex >= 0) {
      state.vertexDrag = { index: vertex };
      setCursor('move');
      return;
    }

    if (state.tool === 'rect') {
      state.dragging = true;
      state.draft = [[Math.round(wx), Math.round(wz)], [Math.round(wx), Math.round(wz)],
        [Math.round(wx), Math.round(wz)], [Math.round(wx), Math.round(wz)]];
    } else if (state.tool === 'poly') {
      state.polygon.push([Math.round(wx), Math.round(wz)]);
      draw();
      updateSelectionInfo();
    }
  });

  canvas.addEventListener('pointermove', (event) => {
    if (!state.world || !state.image) return;
    const [px, py] = localPoint(event);
    if (state.panning) {
      state.view.ox = state.panning.ox + (px - state.panning.px);
      state.view.oy = state.panning.oy + (py - state.panning.py);
      draw();
      return;
    }
    const [wx, wz] = screenToWorld(px, py);
    $('coordInfo').textContent = `X ${Math.round(wx)}  Z ${Math.round(wz)}`;

    if (state.vertexDrag) {
      state.polygon[state.vertexDrag.index] = [Math.round(wx), Math.round(wz)];
      draw();
      updateSelectionInfo();
      return;
    }

    if (state.dragging && state.draft) {
      const [x0, z0] = state.draft[0];
      state.draft = [[x0, z0], [Math.round(wx), z0], [Math.round(wx), Math.round(wz)], [x0, Math.round(wz)]];
      draw();
      return;
    }

    setCursor(vertexAt(px, py) >= 0 ? 'move' : state.tool === 'pan' ? 'grab' : 'crosshair');
  });

  canvas.addEventListener('pointerup', () => {
    if (state.vertexDrag) {
      state.vertexDrag = null;
      setCursor('crosshair');
      return;
    }
    if (state.panning) {
      state.panning = null;
      setCursor(state.tool === 'pan' ? 'grab' : 'crosshair');
      return;
    }
    if (state.dragging && state.draft) {
      const xs = state.draft.map((p) => p[0]);
      const zs = state.draft.map((p) => p[1]);
      if (Math.max(...xs) - Math.min(...xs) >= 8 && Math.max(...zs) - Math.min(...zs) >= 8) {
        state.polygon = state.draft;
        updateSelectionInfo();
      }
      state.draft = null;
      state.dragging = false;
      draw();
    }
  });

  canvas.addEventListener('dblclick', (event) => {
    if (state.tool !== 'poly' || state.polygon.length < 4) return;
    // a double click adds the point twice; drop the duplicate so the outline stays clean
    const last = state.polygon[state.polygon.length - 1];
    const previous = state.polygon[state.polygon.length - 2];
    if (Math.hypot(last[0] - previous[0], last[1] - previous[1]) <= 3) state.polygon.pop();
    draw();
    updateSelectionInfo();
    event.preventDefault();
  });

  canvas.addEventListener('wheel', (event) => {
    if (!state.image) return;
    event.preventDefault();
    const [px, py] = localPoint(event);
    const before = screenToWorld(px, py);
    const factor = event.deltaY < 0 ? 1.15 : 1 / 1.15;
    state.zoom = Math.min(8, Math.max(1, state.zoom * factor));
    fit();
    const after = screenToWorld(px, py);
    state.view.ox += (after[0] - before[0]) / state.world.width * state.image.width * state.view.scale;
    state.view.oy += (after[1] - before[1]) / state.world.depth * state.image.height * state.view.scale;
    draw();
  }, { passive: false });

  function localPoint(event) {
    const rect = canvas.getBoundingClientRect();
    return [event.clientX - rect.left, event.clientY - rect.top];
  }

  // exposed for the headless selection test
  window.__campusSelection = {
    get polygon() {
      return state.polygon.map((point) => [...point]);
    },
    get view() {
      return { ...state.view };
    },
    get imageSize() {
      return state.image ? { width: state.image.width, height: state.image.height } : null;
    },
    get bounds() {
      return state.world ? [...state.world.bounds] : null;
    },
    worldToScreen,
    screenToWorld,
  };

  // ---------------------------------------------------------------- toolbar
  document.querySelectorAll('[data-tool]').forEach((button) => {
    button.addEventListener('click', () => {
      state.tool = button.dataset.tool;
      document.querySelectorAll('[data-tool]').forEach((item) => item.classList.toggle('active', item === button));
    });
  });

  $('btnUndo').addEventListener('click', () => {
    state.polygon.pop();
    draw();
    updateSelectionInfo();
  });

  $('btnClear').addEventListener('click', () => {
    state.polygon = [];
    state.draft = null;
    draw();
    updateSelectionInfo();
  });

  $('btnAll').addEventListener('click', () => {
    if (!state.world) return;
    const [x0, z0, x1, z1] = state.world.bounds;
    state.polygon = [[x0, z0], [x1, z0], [x1, z1], [x0, z1]];
    draw();
    updateSelectionInfo();
  });

  document.querySelectorAll('[data-h]').forEach((button) => {
    button.addEventListener('click', () => {
      const [low, high] = button.dataset.h.split(',');
      $('yMin').value = low;
      $('yMax').value = high;
    });
  });

  $('btnLoadMarkers').addEventListener('click', () => {
    $('markers').value = JSON.stringify([
      { name: '图书馆', x: 0, z: -259, y: 40, category: '图书馆', description: '示例地标，可替换成 Dynmap 的 marker_world.json' },
    ], null, 2);
  });

  // ---------------------------------------------------------------- tasks
  function watchTask(taskId, onDone) {
    clearInterval(state.poll);
    $('progressBox').hidden = false;
    $('log').textContent = '';
    $('barFill').style.width = '0%';
    state.poll = setInterval(async () => {
      try {
        const response = await fetch(BASE_URL + 'api/task/' + taskId);
        const task = await response.json();
        if (!response.ok) throw new Error(task.error || '任务查询失败');
        $('barFill').style.width = Math.round(task.progress * 100) + '%';
        $('progressPct').textContent = Math.round(task.progress * 100) + '%';
        $('log').textContent = task.log.join('\n');
        $('log').scrollTop = $('log').scrollHeight;
        if (task.state === 'done') {
          clearInterval(state.poll);
          $('progressText').textContent = '完成';
          onDone(task.result);
        } else if (task.state === 'error') {
          clearInterval(state.poll);
          $('progressText').textContent = '失败：' + task.error;
          $('btnUpload').disabled = false;
          $('btnBuild').disabled = false;
        } else {
          $('progressText').textContent = task.kind === 'survey' ? '扫描世界…' : '转换中…';
        }
      } catch (error) {
        clearInterval(state.poll);
        $('progressText').textContent = '任务中断：' + error.message;
      }
    }, 700);
  }

  async function build() {
    if (!state.worldId) return;
    if (state.polygon.length < 3) {
      $('progressText').textContent = '请先圈出选区';
      $('progressBox').hidden = false;
      return;
    }
    const markersText = $('markers').value.trim();
    if (markersText && !/^https?:\/\//i.test(markersText)) {
      try {
        JSON.parse(markersText);
      } catch (error) {
        $('progressText').textContent = '地标不是合法 JSON（可以清空该框，或粘贴 marker_world.json 的 URL）';
        $('progressBox').hidden = false;
        return;
      }
    }
    $('btnBuild').disabled = true;
    $('result').hidden = true;
    const body = {
      worldId: state.worldId,
      polygon: state.polygon,
      height: [Number($('yMin').value), Number($('yMax').value)],
      name: $('name').value || 'campus',
      markers: $('markers').value,
    };
    try {
      const response = await fetch(BASE_URL + 'api/build', {
        method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body),
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || '生成失败');
      watchTask(payload.task, handleBuild);
    } catch (error) {
      $('progressText').textContent = '生成失败：' + error.message;
      $('progressBox').hidden = false;
      $('btnBuild').disabled = false;
    }
  }

  function handleBuild(result) {
    $('btnBuild').disabled = false;
    $('result').hidden = false;
    const manifest = result.manifest || {};
    const world = result.world || {};
    const rows = [
      ['资源名', `${manifest.name || ''}`],
      ['来源存档', `${manifest.source || ''}`],
      ['X / Z', `${world.minX}..${world.maxX} / ${world.minZ}..${world.maxZ}`],
      ['Y', `${world.minY}..${world.maxY}`],
      ['区块', `${manifest.tiles || 0} 个 tile`],
      ['地标', `${manifest.landmarks || 0} 个`],
      ['传送落点', `${manifest.visitPoints || 0} 个`],
      ['包大小', `${((result.zipBytes || 0) / 1048576).toFixed(1)} MB`],
      ['生成环境', `${manifest.client || ''}`],
    ];
    if (result.landmarksOutside && result.landmarksOutside.length) {
      rows.push(['边界外地标', `${result.landmarksOutside.length} 个（地图上不显示）`]);
    }
    $('summary').innerHTML = rows.map(([key, value]) =>
      `<div><dt>${key}</dt><dd>${escapeHtml(value)}</dd></div>`).join('');
    $('btnDownload').href = BASE_URL + result.zip;
    $('outputPath').textContent = result.output;
    $('preview').src = BASE_URL + 'api/preview/' + result.zip.split('/').pop() + '?t=' + Date.now();
    const note = $('campusNote');
    note.hidden = false;
    note.innerHTML = '解压后把 <code>assets/</code> 覆盖到 <code>campus/assets/</code>，' +
      '再执行 <code>node scripts/build-deploy.mjs</code> 重新打包站点。';
    $('result').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function escapeHtml(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, (c) => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
  }

  $('btnUpload').addEventListener('click', upload);
  $('btnBuild').addEventListener('click', build);
  window.addEventListener('resize', resize);
  window.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      state.draft = null;
      draw();
    }
  });

  loadConfig();
})();

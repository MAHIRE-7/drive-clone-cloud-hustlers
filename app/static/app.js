(() => {
  const state = {
    currentPath: "",
    viewMode: "grid",
    searchQuery: "",
    folders: [],
    files: [],
    breadcrumbs: [{ name: "My Drive", path: "" }],
    searchResults: null,
    activeRenameItem: null,
    activeMoveItem: null,
    selectedMoveDestination: "",
    activeDeleteItem: null,
  };

  const els = {
    brandHomeBtn: document.getElementById("brandHomeBtn"),
    newMenuBtn: document.getElementById("newMenuBtn"),
    newDropdown: document.getElementById("newDropdown"),
    menuNewFolder: document.getElementById("menuNewFolder"),
    menuUploadFiles: document.getElementById("menuUploadFiles"),
    menuUploadFolder: document.getElementById("menuUploadFolder"),
    navMyDrive: document.getElementById("navMyDrive"),
    backendPill: document.getElementById("backendPill"),
    storageBucket: document.getElementById("storageBucket"),
    storageStats: document.getElementById("storageStats"),
    storageMessage: document.getElementById("storageMessage"),
    searchInput: document.getElementById("searchInput"),
    clearSearchBtn: document.getElementById("clearSearchBtn"),
    refreshBtn: document.getElementById("refreshBtn"),
    gridViewBtn: document.getElementById("gridViewBtn"),
    listViewBtn: document.getElementById("listViewBtn"),
    driveCanvas: document.getElementById("driveCanvas"),
    breadcrumbs: document.getElementById("breadcrumbs"),
    quickNewFolderBtn: document.getElementById("quickNewFolderBtn"),
    quickUploadBtn: document.getElementById("quickUploadBtn"),
    uploadBanner: document.getElementById("uploadBanner"),
    uploadBannerText: document.getElementById("uploadBannerText"),
    contentArea: document.getElementById("contentArea"),
    dropOverlay: document.getElementById("dropOverlay"),
    dropTargetLabel: document.getElementById("dropTargetLabel"),
    fileInput: document.getElementById("fileInput"),
    folderInput: document.getElementById("folderInput"),
    folderModal: document.getElementById("folderModal"),
    folderForm: document.getElementById("folderForm"),
    folderNameInput: document.getElementById("folderNameInput"),
    renameModal: document.getElementById("renameModal"),
    renameForm: document.getElementById("renameForm"),
    renameInput: document.getElementById("renameInput"),
    moveModal: document.getElementById("moveModal"),
    moveModalTitle: document.getElementById("moveModalTitle"),
    folderPicker: document.getElementById("folderPicker"),
    confirmMoveBtn: document.getElementById("confirmMoveBtn"),
    deleteModal: document.getElementById("deleteModal"),
    deleteConfirmText: document.getElementById("deleteConfirmText"),
    confirmDeleteBtn: document.getElementById("confirmDeleteBtn"),
    previewModal: document.getElementById("previewModal"),
    previewTitle: document.getElementById("previewTitle"),
    previewMeta: document.getElementById("previewMeta"),
    previewDownloadLink: document.getElementById("previewDownloadLink"),
    previewBody: document.getElementById("previewBody"),
    openS3TestBtn: document.getElementById("openS3TestBtn"),
    s3TestModal: document.getElementById("s3TestModal"),
    s3TestForm: document.getElementById("s3TestForm"),
    testBucketInput: document.getElementById("testBucketInput"),
    testRegionInput: document.getElementById("testRegionInput"),
    testPrefixInput: document.getElementById("testPrefixInput"),
    testEndpointInput: document.getElementById("testEndpointInput"),
    testUseSavedCheckbox: document.getElementById("testUseSavedCheckbox"),
    testWriteProbeCheckbox: document.getElementById("testWriteProbeCheckbox"),
    testAccessKeyInput: document.getElementById("testAccessKeyInput"),
    testSecretKeyInput: document.getElementById("testSecretKeyInput"),
    runS3TestBtn: document.getElementById("runS3TestBtn"),
    s3TestResults: document.getElementById("s3TestResults"),
    awsLogsPanel: document.getElementById("awsLogsPanel"),
    awsLogsCount: document.getElementById("awsLogsCount"),
    awsLogsLevelFilter: document.getElementById("awsLogsLevelFilter"),
    awsLogsAutoRefresh: document.getElementById("awsLogsAutoRefresh"),
    awsLogsRefreshBtn: document.getElementById("awsLogsRefreshBtn"),
    awsLogsClearBtn: document.getElementById("awsLogsClearBtn"),
    awsLogsToggleBtn: document.getElementById("awsLogsToggleBtn"),
    awsLogsBody: document.getElementById("awsLogsBody"),
    itemActionMenu: document.getElementById("itemActionMenu"),
    toastContainer: document.getElementById("toastContainer"),
  };

  function showToast(message, isError = false) {
    const toast = document.createElement("div");
    toast.className = isError ? "toast error" : "toast";
    toast.textContent = message;
    els.toastContainer.appendChild(toast);
    setTimeout(() => toast.remove(), 3500);
  }

  async function apiFetch(url, options = {}) {
    const res = await fetch(url, options);
    if (!res.ok) {
      let detail = `Request failed (${res.status})`;
      try {
        const body = await res.json();
        if (body.detail) detail = body.detail;
      } catch (_) {}
      throw new Error(detail);
    }
    if (res.status === 204) return null;
    return res.json();
  }

  function formatBytes(bytes) {
    if (!bytes) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let val = bytes;
    let idx = 0;
    while (val >= 1024 && idx < units.length - 1) {
      val /= 1024;
      idx += 1;
    }
    return `${val < 10 && idx > 0 ? val.toFixed(1) : Math.round(val)} ${units[idx]}`;
  }

  function formatDate(iso) {
    if (!iso) return "-";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "-";
    return d.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function folderSvg() {
    return `<svg viewBox="0 0 24 24" width="22" height="22" fill="#5f6368"><path d="M10 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2h-8l-2-2z"/></svg>`;
  }

  function fileSvg(contentType = "", name = "") {
    let color = "#4285f4";
    const lower = name.toLowerCase();
    if (contentType.startsWith("image/")) color = "#ea4335";
    else if (contentType.includes("pdf") || lower.endsWith(".pdf")) color = "#d93025";
    else if (contentType.startsWith("video/")) color = "#9334e6";
    else if (contentType.startsWith("audio/")) color = "#f29900";
    else if (
      contentType.startsWith("text/") ||
      /\.(json|py|js|ts|md|csv|yml|yaml|html|css)$/i.test(lower)
    ) {
      color = "#0f9d58";
    }
    return `<svg viewBox="0 0 24 24" width="22" height="22" fill="${color}"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6zm1 7V3.5L19.5 8H15z"/></svg>`;
  }

  function isImage(item) {
    return (item.content_type || "").startsWith("image/");
  }

  function isTextLike(item) {
    const ctype = item.content_type || "";
    const lower = item.name.toLowerCase();
    return (
      ctype.startsWith("text/") ||
      ctype === "application/json" ||
      ctype === "application/xml" ||
      /\.(txt|md|py|js|ts|tsx|jsx|json|csv|yaml|yml|toml|ini|log|html|css|sql|sh|env)$/i.test(lower)
    );
  }

  async function refreshStatus() {
    try {
      const status = await apiFetch("/api/status");
      els.backendPill.className = "backend-pill";
      if (!status.connected) {
        els.backendPill.classList.add("error");
        els.backendPill.textContent = "Disconnected";
      } else if (status.backend === "s3") {
        els.backendPill.classList.add("s3");
        els.backendPill.textContent = "AWS S3";
      } else {
        els.backendPill.textContent = "Local S3 Sim";
      }
      const prefix = status.root_prefix ? `/${status.root_prefix}` : "";
      els.storageBucket.textContent = `${status.bucket}${prefix}`;
      els.storageStats.textContent = `${status.total_folders} folders · ${status.total_files} files · ${formatBytes(status.total_bytes)}`;
      els.storageMessage.textContent = status.message || "";
    } catch (err) {
      els.backendPill.className = "backend-pill error";
      els.backendPill.textContent = "Error";
      els.storageMessage.textContent = err.message;
    }
  }

  async function loadFolder(path = "") {
    state.currentPath = path;
    state.searchQuery = "";
    state.searchResults = null;
    els.searchInput.value = "";
    els.clearSearchBtn.classList.add("hidden");

    try {
      const data = await apiFetch(`/api/items?path=${encodeURIComponent(path)}`);
      state.folders = data.folders;
      state.files = data.files;
      state.breadcrumbs = data.breadcrumbs;
      renderBreadcrumbs();
      renderContent();
      refreshStatus();
      refreshAwsLogs();
    } catch (err) {
      showToast(err.message, true);
      refreshAwsLogs();
    }
  }

  async function runSearch(query) {
    const trimmed = query.trim();
    state.searchQuery = trimmed;
    if (!trimmed) {
      els.clearSearchBtn.classList.add("hidden");
      await loadFolder(state.currentPath);
      return;
    }
    els.clearSearchBtn.classList.remove("hidden");
    try {
      const data = await apiFetch(`/api/search?q=${encodeURIComponent(trimmed)}`);
      state.searchResults = data.items;
      renderBreadcrumbs();
      renderContent();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function renderBreadcrumbs() {
    els.breadcrumbs.innerHTML = "";
    if (state.searchResults !== null) {
      const label = document.createElement("span");
      label.className = "crumb-btn current";
      label.textContent = `Search results for "${state.searchQuery}" (${state.searchResults.length})`;
      els.breadcrumbs.appendChild(label);
      return;
    }

    state.breadcrumbs.forEach((crumb, idx) => {
      if (idx > 0) {
        const sep = document.createElement("span");
        sep.className = "crumb-sep";
        sep.textContent = "›";
        els.breadcrumbs.appendChild(sep);
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className =
        idx === state.breadcrumbs.length - 1 ? "crumb-btn current" : "crumb-btn";
      btn.textContent = crumb.name;
      btn.addEventListener("click", () => loadFolder(crumb.path));
      els.breadcrumbs.appendChild(btn);
    });

    const currentCrumb = state.breadcrumbs[state.breadcrumbs.length - 1];
    els.dropTargetLabel.textContent = currentCrumb ? currentCrumb.name : "My Drive";
  }

  function renderContent() {
    els.contentArea.innerHTML = "";
    closeItemMenu();

    let folders = state.folders;
    let files = state.files;
    const isSearch = state.searchResults !== null;

    if (isSearch) {
      folders = state.searchResults.filter((i) => i.type === "folder");
      files = state.searchResults.filter((i) => i.type === "file");
    }

    if (folders.length === 0 && files.length === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.innerHTML = `
        <svg viewBox="0 0 24 24" width="48" height="48" fill="none" stroke="#9aa0a6" stroke-width="1.5">
          <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>
        </svg>
        <h4>${isSearch ? "No matching files or folders" : "This folder is empty"}</h4>
        <p>${
          isSearch
            ? "Try a different search term."
            : "Create a folder or drag and drop files here to upload them to your bucket."
        }</p>
      `;
      els.contentArea.appendChild(empty);
      return;
    }

    if (state.viewMode === "list") {
      renderListView([...folders, ...files], isSearch);
      return;
    }

    if (folders.length > 0) {
      const heading = document.createElement("div");
      heading.className = "section-heading";
      heading.textContent = "Folders";
      els.contentArea.appendChild(heading);

      const grid = document.createElement("div");
      grid.className = "grid-items";
      folders.forEach((folder) => grid.appendChild(createFolderCard(folder, isSearch)));
      els.contentArea.appendChild(grid);
    }

    if (files.length > 0) {
      const heading = document.createElement("div");
      heading.className = "section-heading";
      heading.textContent = "Files";
      els.contentArea.appendChild(heading);

      const grid = document.createElement("div");
      grid.className = "grid-items";
      files.forEach((file) => grid.appendChild(createFileCard(file, isSearch)));
      els.contentArea.appendChild(grid);
    }
  }

  function createMenuTrigger(item) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "icon-btn";
    btn.title = "More actions";
    btn.innerHTML = "&#8942;";
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openItemMenu(item, btn);
    });
    return btn;
  }

  function createFolderCard(folder, showLocation) {
    const card = document.createElement("div");
    card.className = "item-card";
    card.addEventListener("dblclick", () => loadFolder(folder.path));

    const top = document.createElement("div");
    top.className = "item-card-top";

    const titleRow = document.createElement("div");
    titleRow.className = "item-title-row";
    titleRow.innerHTML = folderSvg();

    const nameSpan = document.createElement("span");
    nameSpan.className = "item-name";
    nameSpan.title = folder.name;
    nameSpan.textContent = folder.name;
    titleRow.appendChild(nameSpan);

    top.appendChild(titleRow);
    top.appendChild(createMenuTrigger(folder));
    card.appendChild(top);

    if (showLocation) {
      const meta = document.createElement("div");
      meta.className = "item-meta";
      meta.textContent = folder.parent_path ? `In /${folder.parent_path}` : "In My Drive";
      card.appendChild(meta);
    }

    return card;
  }

  function createFileCard(file, showLocation) {
    const card = document.createElement("div");
    card.className = "item-card";
    card.addEventListener("dblclick", () => openPreview(file));

    const top = document.createElement("div");
    top.className = "item-card-top";

    const titleRow = document.createElement("div");
    titleRow.className = "item-title-row";
    titleRow.innerHTML = fileSvg(file.content_type || "", file.name);

    const nameSpan = document.createElement("span");
    nameSpan.className = "item-name";
    nameSpan.title = file.name;
    nameSpan.textContent = file.name;
    titleRow.appendChild(nameSpan);

    top.appendChild(titleRow);
    top.appendChild(createMenuTrigger(file));
    card.appendChild(top);

    const thumb = document.createElement("div");
    thumb.className = "file-thumb-box";
    if (isImage(file)) {
      const img = document.createElement("img");
      img.src = `/api/files/preview?path=${encodeURIComponent(file.path)}`;
      img.alt = file.name;
      img.loading = "lazy";
      thumb.appendChild(img);
    } else {
      thumb.innerHTML = fileSvg(file.content_type || "", file.name).replace(
        'width="22" height="22"',
        'width="42" height="42"'
      );
    }
    card.appendChild(thumb);

    const meta = document.createElement("div");
    meta.className = "item-meta";
    const left = document.createElement("span");
    left.textContent = formatBytes(file.size);
    const right = document.createElement("span");
    right.textContent = showLocation
      ? file.parent_path || "My Drive"
      : formatDate(file.last_modified);
    meta.appendChild(left);
    meta.appendChild(right);
    card.appendChild(meta);

    return card;
  }

  function renderListView(items, showLocation) {
    const table = document.createElement("table");
    table.className = "list-table";
    table.innerHTML = `
      <thead>
        <tr>
          <th>Name</th>
          <th>${showLocation ? "Location" : "Last Modified"}</th>
          <th>Size</th>
          <th style="width: 48px;"></th>
        </tr>
      </thead>
      <tbody></tbody>
    `;
    const tbody = table.querySelector("tbody");

    items.forEach((item) => {
      const tr = document.createElement("tr");
      tr.className = "list-row";
      tr.addEventListener("dblclick", () => {
        if (item.type === "folder") loadFolder(item.path);
        else openPreview(item);
      });

      const tdName = document.createElement("td");
      const nameWrap = document.createElement("div");
      nameWrap.className = "list-name-cell";
      nameWrap.innerHTML =
        item.type === "folder"
          ? folderSvg()
          : fileSvg(item.content_type || "", item.name);
      const nameSpan = document.createElement("span");
      nameSpan.textContent = item.name;
      nameWrap.appendChild(nameSpan);
      tdName.appendChild(nameWrap);

      const tdMeta = document.createElement("td");
      tdMeta.className = "list-subpath";
      tdMeta.textContent = showLocation
        ? item.parent_path ? `/${item.parent_path}` : "My Drive"
        : formatDate(item.last_modified);

      const tdSize = document.createElement("td");
      tdSize.className = "list-subpath";
      tdSize.textContent = item.type === "folder" ? "—" : formatBytes(item.size);

      const tdActions = document.createElement("td");
      tdActions.appendChild(createMenuTrigger(item));

      tr.appendChild(tdName);
      tr.appendChild(tdMeta);
      tr.appendChild(tdSize);
      tr.appendChild(tdActions);
      tbody.appendChild(tr);
    });

    els.contentArea.appendChild(table);
  }

  function closeItemMenu() {
    els.itemActionMenu.classList.add("hidden");
    els.itemActionMenu.innerHTML = "";
  }

  function openItemMenu(item, anchorBtn) {
    els.itemActionMenu.innerHTML = "";
    const actions = [];

    if (item.type === "folder") {
      actions.push({ label: "Open", fn: () => loadFolder(item.path) });
    } else {
      actions.push({ label: "Preview", fn: () => openPreview(item) });
      actions.push({
        label: "Download",
        fn: () => {
          window.location.href = `/api/files/download?path=${encodeURIComponent(item.path)}`;
        },
      });
    }

    actions.push({ label: "Rename", fn: () => openRenameModal(item) });
    actions.push({ label: "Move to...", fn: () => openMoveModal(item) });
    actions.push({ label: "Delete", danger: true, fn: () => openDeleteModal(item) });

    actions.forEach((act) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = act.danger ? "dropdown-item danger" : "dropdown-item";
      btn.textContent = act.label;
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        closeItemMenu();
        act.fn();
      });
      els.itemActionMenu.appendChild(btn);
    });

    els.itemActionMenu.classList.remove("hidden");
    const rect = anchorBtn.getBoundingClientRect();
    const menuWidth = 190;
    const left = Math.min(rect.right - menuWidth, window.innerWidth - menuWidth - 12);
    const top = Math.min(rect.bottom + 4, window.innerHeight - 210);
    els.itemActionMenu.style.left = `${Math.max(12, left)}px`;
    els.itemActionMenu.style.top = `${Math.max(12, top)}px`;
  }

  function openModal(id) {
    document.getElementById(id).classList.remove("hidden");
  }

  function closeModal(id) {
    document.getElementById(id).classList.add("hidden");
    if (id === "previewModal") {
      els.previewBody.innerHTML = "";
    }
  }

  function openNewFolderModal() {
    els.newDropdown.classList.add("hidden");
    els.folderNameInput.value = "";
    openModal("folderModal");
    setTimeout(() => els.folderNameInput.focus(), 30);
  }

  function openRenameModal(item) {
    state.activeRenameItem = item;
    els.renameInput.value = item.name;
    openModal("renameModal");
    setTimeout(() => {
      els.renameInput.focus();
      els.renameInput.select();
    }, 30);
  }

  async function openMoveModal(item) {
    state.activeMoveItem = item;
    state.selectedMoveDestination = "";
    els.moveModalTitle.textContent = `Move "${item.name}"`;
    els.folderPicker.innerHTML = "<div style='padding:10px;color:#5f6368'>Loading folders...</div>";
    openModal("moveModal");

    try {
      const folders = await apiFetch("/api/folders");
      els.folderPicker.innerHTML = "";

      const options = [{ name: "My Drive (Root)", path: "" }, ...folders.map((f) => ({ name: f.path, path: f.path }))];
      options.forEach((opt) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = opt.path === "" ? "picker-option selected" : "picker-option";
        btn.innerHTML = `${folderSvg()} <span>${opt.name}</span>`;

        const isSelfOrChild =
          item.type === "folder" &&
          (opt.path === item.path || opt.path.startsWith(`${item.path}/`));
        const isCurrentParent = opt.path === item.parent_path;

        if (isSelfOrChild || isCurrentParent) {
          btn.disabled = true;
          if (isCurrentParent && opt.path === "") {
            btn.classList.remove("selected");
          }
        }

        btn.addEventListener("click", () => {
          els.folderPicker
            .querySelectorAll(".picker-option")
            .forEach((el) => el.classList.remove("selected"));
          btn.classList.add("selected");
          state.selectedMoveDestination = opt.path;
        });
        els.folderPicker.appendChild(btn);
      });

      const firstEnabled = els.folderPicker.querySelector(".picker-option:not(:disabled)");
      if (firstEnabled && els.folderPicker.querySelector(".picker-option.selected")?.disabled) {
        firstEnabled.click();
      }
    } catch (err) {
      showToast(err.message, true);
      closeModal("moveModal");
    }
  }

  function openDeleteModal(item) {
    state.activeDeleteItem = item;
    els.deleteConfirmText.textContent =
      item.type === "folder"
        ? `Delete folder "${item.name}" and ALL files and subfolders inside it from the bucket?`
        : `Delete file "${item.name}" from the bucket?`;
    openModal("deleteModal");
  }

  async function openPreview(item) {
    const previewUrl = `/api/files/preview?path=${encodeURIComponent(item.path)}`;
    const downloadUrl = `/api/files/download?path=${encodeURIComponent(item.path)}`;
    els.previewTitle.textContent = item.name;
    els.previewMeta.textContent = `${formatBytes(item.size)} · ${item.content_type || "file"}`;
    els.previewDownloadLink.href = downloadUrl;
    els.previewBody.innerHTML = `<div class="spinner"></div>`;
    openModal("previewModal");

    const ctype = item.content_type || "";
    if (isImage(item)) {
      const img = document.createElement("img");
      img.src = previewUrl;
      img.alt = item.name;
      els.previewBody.innerHTML = "";
      els.previewBody.appendChild(img);
    } else if (ctype === "application/pdf" || item.name.toLowerCase().endsWith(".pdf")) {
      const frame = document.createElement("iframe");
      frame.src = previewUrl;
      els.previewBody.innerHTML = "";
      els.previewBody.appendChild(frame);
    } else if (ctype.startsWith("video/")) {
      const video = document.createElement("video");
      video.src = previewUrl;
      video.controls = true;
      els.previewBody.innerHTML = "";
      els.previewBody.appendChild(video);
    } else if (ctype.startsWith("audio/")) {
      const audio = document.createElement("audio");
      audio.src = previewUrl;
      audio.controls = true;
      els.previewBody.innerHTML = "";
      els.previewBody.appendChild(audio);
    } else if (isTextLike(item)) {
      try {
        const res = await fetch(previewUrl);
        const text = await res.text();
        const pre = document.createElement("pre");
        pre.textContent = text;
        els.previewBody.innerHTML = "";
        els.previewBody.appendChild(pre);
      } catch (err) {
        els.previewBody.textContent = `Could not load preview: ${err.message}`;
      }
    } else {
      els.previewBody.innerHTML = `
        <div class="empty-state">
          <h4>No preview available</h4>
          <p>Use the Download button above to open "${item.name}".</p>
        </div>
      `;
    }
  }

  async function uploadFileList(fileList, useRelativePaths = false) {
    const items = Array.from(fileList || []);
    if (items.length === 0) return;

    const formData = new FormData();
    formData.append("folder_path", state.currentPath);
    items.forEach((file) => {
      formData.append("files", file);
      if (useRelativePaths && file.webkitRelativePath) {
        formData.append("relative_paths", file.webkitRelativePath);
      } else {
        formData.append("relative_paths", file.name);
      }
    });

    els.uploadBanner.classList.remove("hidden");
    els.uploadBannerText.textContent = `Uploading ${items.length} file${items.length > 1 ? "s" : ""} to bucket...`;

    try {
      const result = await apiFetch("/api/files/upload", {
        method: "POST",
        body: formData,
      });
      showToast(`Uploaded ${result.uploaded.length} file(s)`);
      await loadFolder(state.currentPath);
    } catch (err) {
      showToast(err.message, true);
    } finally {
      els.uploadBanner.classList.add("hidden");
    }
  }

  // Event listeners
  els.brandHomeBtn.addEventListener("click", () => loadFolder(""));
  els.navMyDrive.addEventListener("click", () => loadFolder(""));
  els.refreshBtn.addEventListener("click", () => {
    if (state.searchResults !== null) runSearch(state.searchQuery);
    else loadFolder(state.currentPath);
  });

  els.newMenuBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    els.newDropdown.classList.toggle("hidden");
  });

  els.menuNewFolder.addEventListener("click", openNewFolderModal);
  els.quickNewFolderBtn.addEventListener("click", openNewFolderModal);

  els.menuUploadFiles.addEventListener("click", () => {
    els.newDropdown.classList.add("hidden");
    els.fileInput.click();
  });
  els.quickUploadBtn.addEventListener("click", () => els.fileInput.click());

  els.menuUploadFolder.addEventListener("click", () => {
    els.newDropdown.classList.add("hidden");
    els.folderInput.click();
  });

  els.fileInput.addEventListener("change", (e) => {
    uploadFileList(e.target.files, false);
    e.target.value = "";
  });

  els.folderInput.addEventListener("change", (e) => {
    uploadFileList(e.target.files, true);
    e.target.value = "";
  });

  els.gridViewBtn.addEventListener("click", () => {
    state.viewMode = "grid";
    els.gridViewBtn.classList.add("active");
    els.listViewBtn.classList.remove("active");
    renderContent();
  });

  els.listViewBtn.addEventListener("click", () => {
    state.viewMode = "list";
    els.listViewBtn.classList.add("active");
    els.gridViewBtn.classList.remove("active");
    renderContent();
  });

  let searchTimer = null;
  els.searchInput.addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    const val = e.target.value;
    searchTimer = setTimeout(() => runSearch(val), 250);
  });

  els.clearSearchBtn.addEventListener("click", () => loadFolder(state.currentPath));

  // Modal close buttons & backdrop clicks
  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
  });

  document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) closeModal(backdrop.id);
    });
  });

  document.addEventListener("click", () => {
    els.newDropdown.classList.add("hidden");
    closeItemMenu();
  });

  // Create Folder submit
  els.folderForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = els.folderNameInput.value.trim();
    if (!name) return;
    try {
      await apiFetch("/api/folders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ parent_path: state.currentPath, name }),
      });
      closeModal("folderModal");
      showToast(`Created folder "${name}"`);
      await loadFolder(state.currentPath);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Rename submit
  els.renameForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const item = state.activeRenameItem;
    const newName = els.renameInput.value.trim();
    if (!item || !newName) return;
    try {
      await apiFetch("/api/items/rename", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          path: item.path,
          new_name: newName,
          item_type: item.type,
        }),
      });
      closeModal("renameModal");
      showToast(`Renamed to "${newName}"`);
      if (state.searchResults !== null) await runSearch(state.searchQuery);
      else await loadFolder(state.currentPath);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Move submit
  els.confirmMoveBtn.addEventListener("click", async () => {
    const item = state.activeMoveItem;
    if (!item) return;
    try {
      await apiFetch("/api/items/move", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          source_path: item.path,
          destination_folder: state.selectedMoveDestination,
          item_type: item.type,
        }),
      });
      closeModal("moveModal");
      showToast(`Moved "${item.name}"`);
      if (state.searchResults !== null) await runSearch(state.searchQuery);
      else await loadFolder(state.currentPath);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Delete submit
  els.confirmDeleteBtn.addEventListener("click", async () => {
    const item = state.activeDeleteItem;
    if (!item) return;
    try {
      await apiFetch(
        `/api/items?path=${encodeURIComponent(item.path)}&item_type=${encodeURIComponent(item.type)}`,
        { method: "DELETE" }
      );
      closeModal("deleteModal");
      showToast(`Deleted "${item.name}"`);
      if (state.searchResults !== null) await runSearch(state.searchQuery);
      else await loadFolder(state.currentPath);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Test S3 Modal
  async function openS3TestModal() {
    els.s3TestResults.classList.add("hidden");
    els.s3TestResults.innerHTML = "";
    els.testAccessKeyInput.value = "";
    els.testSecretKeyInput.value = "";
    openModal("s3TestModal");
    try {
      const cfg = await apiFetch("/api/s3/config");
      els.testBucketInput.value = cfg.bucket || "";
      els.testRegionInput.value = cfg.region || "";
      els.testPrefixInput.value = cfg.root_prefix || "";
      els.testEndpointInput.value = cfg.endpoint_url || "";
    } catch (_) {}
  }

  function renderS3TestResults(result) {
    els.s3TestResults.classList.remove("hidden");
    els.s3TestResults.innerHTML = "";

    const summary = document.createElement("div");
    summary.className = `s3-test-summary ${result.ok ? "pass" : "fail"}`;
    summary.textContent = result.summary;
    els.s3TestResults.appendChild(summary);

    const meta = document.createElement("div");
    meta.className = "step-detail";
    meta.textContent = `Bucket: ${result.bucket} · Region: ${result.region || "auto"} · Credentials: ${result.credential_source}`;
    els.s3TestResults.appendChild(meta);

    result.steps.forEach((step) => {
      const row = document.createElement("div");
      row.className = "s3-test-step";

      const badge = document.createElement("span");
      badge.className = `step-badge ${step.ok ? "pass" : "fail"}`;
      badge.textContent = step.ok ? "PASS" : "FAIL";

      const text = document.createElement("div");
      const title = document.createElement("strong");
      title.textContent = step.duration_ms ? `${step.name} (${step.duration_ms} ms): ` : `${step.name}: `;
      const detail = document.createElement("span");
      detail.className = "step-detail";
      detail.textContent = step.detail;
      text.appendChild(title);
      text.appendChild(detail);

      row.appendChild(badge);
      row.appendChild(text);
      els.s3TestResults.appendChild(row);
    });
  }

  els.openS3TestBtn.addEventListener("click", openS3TestModal);

  els.s3TestForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    els.runS3TestBtn.disabled = true;
    els.runS3TestBtn.textContent = "Testing...";
    try {
      const result = await apiFetch("/api/s3/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          bucket: els.testBucketInput.value.trim(),
          region: els.testRegionInput.value.trim(),
          root_prefix: els.testPrefixInput.value.trim(),
          endpoint_url: els.testEndpointInput.value.trim(),
          aws_access_key_id: els.testAccessKeyInput.value.trim(),
          aws_secret_access_key: els.testSecretKeyInput.value.trim(),
          use_saved_config: els.testUseSavedCheckbox.checked,
          run_write_test: els.testWriteProbeCheckbox.checked,
        }),
      });
      renderS3TestResults(result);
      refreshAwsLogs();
    } catch (err) {
      showToast(err.message, true);
      refreshAwsLogs();
    } finally {
      els.runS3TestBtn.disabled = false;
      els.runS3TestBtn.textContent = "Run S3 Test";
    }
  });

  // AWS Logs Dashboard Panel
  async function refreshAwsLogs() {
    try {
      const level = els.awsLogsLevelFilter.value;
      const qs = level ? `?limit=200&level=${encodeURIComponent(level)}` : "?limit=200";
      const data = await apiFetch(`/api/logs${qs}`);
      const logs = data.logs || [];
      els.awsLogsCount.textContent = String(logs.length);

      if (logs.length === 0) {
        els.awsLogsBody.innerHTML = `<div class="aws-logs-empty">No AWS logs recorded yet.</div>`;
        return;
      }

      const frag = document.createDocumentFragment();
      logs.forEach((entry) => {
        const line = document.createElement("div");
        line.className = "aws-log-line";

        const timeSpan = document.createElement("span");
        timeSpan.className = "aws-log-time";
        const dt = new Date(entry.timestamp);
        timeSpan.textContent = Number.isNaN(dt.getTime())
          ? entry.timestamp
          : dt.toLocaleTimeString(undefined, { hour12: false });

        const lvlSpan = document.createElement("span");
        lvlSpan.className = `aws-log-lvl ${entry.level}`;
        lvlSpan.textContent = `[${entry.level}]`;

        const srcSpan = document.createElement("span");
        srcSpan.className = "aws-log-src";
        srcSpan.textContent = `[${entry.source}]`;

        const opSpan = document.createElement("span");
        opSpan.className = "aws-log-op";
        opSpan.textContent = entry.operation;

        line.appendChild(timeSpan);
        line.appendChild(lvlSpan);
        line.appendChild(srcSpan);
        line.appendChild(opSpan);

        if (entry.bucket || entry.key) {
          const targetSpan = document.createElement("span");
          targetSpan.className = "aws-log-target";
          const b = entry.bucket ? `s3://${entry.bucket}` : "";
          const k = entry.key ? (b ? `/${entry.key}` : entry.key) : "";
          targetSpan.textContent = `${b}${k}`;
          line.appendChild(targetSpan);
        }

        const msgSpan = document.createElement("span");
        msgSpan.className = "aws-log-msg";
        msgSpan.textContent = `— ${entry.message}`;
        line.appendChild(msgSpan);

        const metaParts = [];
        if (entry.duration_ms != null) metaParts.push(`${entry.duration_ms}ms`);
        if (entry.error_code) metaParts.push(`code=${entry.error_code}`);
        if (entry.request_id) metaParts.push(`req=${entry.request_id}`);
        if (metaParts.length > 0) {
          const metaSpan = document.createElement("span");
          metaSpan.className = "aws-log-meta";
          metaSpan.textContent = `(${metaParts.join(", ")})`;
          line.appendChild(metaSpan);
        }

        frag.appendChild(line);
      });

      const wasAtBottom =
        els.awsLogsBody.scrollHeight - els.awsLogsBody.scrollTop - els.awsLogsBody.clientHeight < 24;
      els.awsLogsBody.innerHTML = "";
      els.awsLogsBody.appendChild(frag);
      if (wasAtBottom) {
        els.awsLogsBody.scrollTop = els.awsLogsBody.scrollHeight;
      }
    } catch (_) {}
  }

  els.awsLogsLevelFilter.addEventListener("change", refreshAwsLogs);
  els.awsLogsRefreshBtn.addEventListener("click", refreshAwsLogs);

  els.awsLogsClearBtn.addEventListener("click", async () => {
    try {
      await apiFetch("/api/logs", { method: "DELETE" });
      await refreshAwsLogs();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  els.awsLogsToggleBtn.addEventListener("click", () => {
    const collapsed = els.awsLogsPanel.classList.toggle("collapsed");
    els.awsLogsToggleBtn.textContent = collapsed ? "Expand" : "Collapse";
  });

  setInterval(() => {
    if (els.awsLogsAutoRefresh.checked && !els.awsLogsPanel.classList.contains("collapsed")) {
      refreshAwsLogs();
    }
  }, 3000);

  // Drag & Drop on Drive canvas
  let dragDepth = 0;
  els.driveCanvas.addEventListener("dragenter", (e) => {
    if (!e.dataTransfer?.types?.includes("Files")) return;
    e.preventDefault();
    dragDepth += 1;
    els.dropOverlay.classList.remove("hidden");
  });

  els.driveCanvas.addEventListener("dragover", (e) => {
    if (!e.dataTransfer?.types?.includes("Files")) return;
    e.preventDefault();
  });

  els.driveCanvas.addEventListener("dragleave", (e) => {
    if (!e.dataTransfer?.types?.includes("Files")) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) els.dropOverlay.classList.add("hidden");
  });

  els.driveCanvas.addEventListener("drop", (e) => {
    e.preventDefault();
    dragDepth = 0;
    els.dropOverlay.classList.add("hidden");
    if (e.dataTransfer?.files?.length) {
      uploadFileList(e.dataTransfer.files, false);
    }
  });

  // Initial load
  loadFolder("");
})();

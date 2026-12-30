document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('download-form');
    const urlInput = document.getElementById('url-input');
    const modeRadios = document.querySelectorAll('input[name="download-mode"]');
    const channelOptions = document.getElementById('channel-options');
    const dateFromInput = document.getElementById('date-from');
    const dateToInput = document.getElementById('date-to');
    const mediaAll = document.getElementById('media-all');
    const mediaVideos = document.getElementById('media-videos');
    const mediaShorts = document.getElementById('media-shorts');
    const mediaStreams = document.getElementById('media-streams');
    const formMessage = document.getElementById('form-message');
    const submitBtn = document.getElementById('submit-btn');

    // Auth & Account Elements
    const accountBadgeBtn = document.getElementById('account-badge-btn');
    const accountUsername = document.getElementById('account-username');
    const loginModal = document.getElementById('login-modal');
    const loginModalTitle = document.getElementById('login-modal-title');
    const loginModalSubtitle = document.getElementById('login-modal-subtitle');
    const loginForm = document.getElementById('login-form');
    const loginUsernameInput = document.getElementById('login-username');
    const loginPasswordInput = document.getElementById('login-password');
    const loginSubmitBtn = document.getElementById('login-submit-btn');
    const loginErrorMsg = document.getElementById('login-error-msg');

    const accountModal = document.getElementById('account-modal');
    const accountModalCloseBtn = document.getElementById('account-modal-close-btn');
    const changePasswordForm = document.getElementById('change-password-form');
    const currentPasswordInput = document.getElementById('current-password');
    const newPasswordInput = document.getElementById('new-password');
    const confirmPasswordInput = document.getElementById('confirm-password');
    const changePassSubmitBtn = document.getElementById('change-pass-submit-btn');
    const changePassMsg = document.getElementById('change-pass-msg');
    const logoutBtn = document.getElementById('logout-btn');

    let isSetupMode = false;
    let currentUser = null;

    // Theme Management (Light/Dark mode)
    const themeToggleBtn = document.getElementById('theme-toggle-btn');

    function getPreferredTheme() {
        const savedTheme = localStorage.getItem('theme');
        if (savedTheme === 'light' || savedTheme === 'dark') {
            return savedTheme;
        }
        if (window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches) {
            return 'light';
        }
        return 'dark';
    }

    function applyTheme(theme) {
        document.documentElement.setAttribute('data-theme', theme);
        if (themeToggleBtn) {
            const isDark = theme === 'dark';
            themeToggleBtn.setAttribute('aria-label', isDark ? 'Switch to light mode' : 'Switch to dark mode');
            themeToggleBtn.setAttribute('title', isDark ? 'Switch to light mode' : 'Switch to dark mode');
        }
    }

    function toggleTheme() {
        const currentTheme = document.documentElement.getAttribute('data-theme') || 'dark';
        const newTheme = currentTheme === 'dark' ? 'light' : 'dark';
        localStorage.setItem('theme', newTheme);
        applyTheme(newTheme);
    }

    // Initialize Theme
    applyTheme(getPreferredTheme());

    if (themeToggleBtn) {
        themeToggleBtn.addEventListener('click', toggleTheme);
    }

    if (window.matchMedia) {
        window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', (e) => {
            if (!localStorage.getItem('theme')) {
                applyTheme(e.matches ? 'light' : 'dark');
            }
        });
    }

    // Get current active mode
    function getActiveMode() {
        const checked = document.querySelector('input[name="download-mode"]:checked');
        return checked ? checked.value : 'single';
    }

    // Set active mode and update UI visibility immediately
    function setActiveMode(mode) {
        const targetRadio = document.querySelector(`input[name="download-mode"][value="${mode}"]`);
        if (targetRadio) {
            targetRadio.checked = true;
        }
        handleModeChange(mode);
    }

    function handleModeChange(mode) {
        if (!channelOptions) return;
        if (mode === 'channel') {
            channelOptions.classList.remove('hidden');
        } else {
            channelOptions.classList.add('hidden');
        }
    }

    modeRadios.forEach(radio => {
        radio.addEventListener('change', () => {
            handleModeChange(radio.value);
        });
        radio.addEventListener('input', () => {
            handleModeChange(radio.value);
        });
    });

    document.querySelectorAll('.segment-label').forEach(label => {
        label.addEventListener('click', () => {
            const forId = label.getAttribute('for');
            const radio = document.getElementById(forId);
            if (radio) {
                radio.checked = true;
                handleModeChange(radio.value);
            }
        });
    });

    // Ensure initial mode is cleanly synced
    handleModeChange(getActiveMode());

    // Auto-detect single, playlist, and channel URLs
    const isVideoUrl = (url) => {
        return /\/video\/|\/watch|\/shorts\/|youtu\.be\/|\/photo\/|vm\.tiktok\.com|vt\.tiktok\.com/.test(url || '');
    };
    const isPlaylistUrl = (url) => /[?&]list=|\/playlist|\/collection\//.test(url || '');
    const isChannelUrl = (url) => {
        if (isVideoUrl(url)) return false;
        return /\/(@|channel\/|c\/|user\/)/.test(url || '');
    };

    function autoDetectMode(value) {
        if (!value) return;
        if (isVideoUrl(value)) {
            setActiveMode('single');
        } else if (isChannelUrl(value)) {
            setActiveMode('channel');
        } else if (isPlaylistUrl(value)) {
            setActiveMode('playlist');
        }
    }

    urlInput.addEventListener('input', (e) => {
        autoDetectMode(e.target.value);
    });

    urlInput.addEventListener('paste', (e) => {
        const pastedText = (e.clipboardData || window.clipboardData)?.getData('text');
        if (pastedText) {
            autoDetectMode(pastedText);
        } else if (urlInput.value) {
            autoDetectMode(urlInput.value);
        }
        setTimeout(() => autoDetectMode(urlInput.value), 0);
    });

    // Handle Media Filter Checkboxes
    function updateMediaCheckboxes() {
        const isAll = mediaAll.checked;
        const subCheckboxes = [mediaVideos, mediaShorts, mediaStreams];
        subCheckboxes.forEach(cb => {
            cb.disabled = isAll;
            const label = cb.closest('.media-checkbox-label');
            if (label) {
                label.classList.toggle('disabled', isAll);
            }
        });
        if (!isAll) {
            const anyChecked = subCheckboxes.some(cb => cb.checked);
            if (!anyChecked) {
                mediaVideos.checked = true;
            }
        }
    }

    if (mediaAll) {
        mediaAll.addEventListener('change', updateMediaCheckboxes);
        updateMediaCheckboxes();
    }

    [mediaVideos, mediaShorts, mediaStreams].forEach(cb => {
        if (cb) {
            cb.addEventListener('change', () => {
                const subCheckboxes = [mediaVideos, mediaShorts, mediaStreams];
                const anyChecked = subCheckboxes.some(c => c.checked);
                if (!anyChecked && mediaAll) {
                    mediaAll.checked = true;
                    updateMediaCheckboxes();
                }
            });
        }
    });

    // State for polling
    let pollTimer = null;
    let isPolling = false;
    let basePollInterval = 1500;
    let maxPollInterval = 10000;
    let currentPollInterval = basePollInterval;

    // Initial auth check and status load
    checkAuthStatus();

    const modal = document.getElementById('confirmation-modal');
    const modalTitle = document.getElementById('modal-title');
    const modalText = document.getElementById('modal-text');
    const modalCancelBtn = document.getElementById('modal-cancel-btn');
    const modalConfirmBtn = document.getElementById('modal-confirm-btn');

    let pendingPlaylistUrl = null;
    let pendingChannelItems = null;

    // Search & Channel Drill-Down Elements
    const searchResultsContainer = document.getElementById('search-results-container');
    const searchResultsView = document.getElementById('search-results-view');
    const searchResultsList = document.getElementById('search-results-list');
    const closeSearchBtn = document.getElementById('close-search-btn');
    const searchBatchBar = document.getElementById('search-batch-bar');
    const searchSelectAll = document.getElementById('search-select-all');
    const searchSelectedCount = document.getElementById('search-selected-count');
    const searchQueueSelectedBtn = document.getElementById('search-queue-selected-btn');
    const channelFilterToggle = document.getElementById('channel-filter-toggle');

    // Channel Drilldown Elements
    const channelDrilldownView = document.getElementById('channel-drilldown-view');
    const channelBackBtn = document.getElementById('channel-back-btn');
    const closeChannelBtn = document.getElementById('close-channel-btn');
    const channelHeroThumb = document.getElementById('channel-hero-thumb');
    const channelHeroTitle = document.getElementById('channel-hero-title');
    const channelHeroHandle = document.getElementById('channel-hero-handle');
    const channelDownloadBtn = document.getElementById('channel-download-btn');
    const channelTabVideos = document.getElementById('channel-tab-videos');
    const channelTabPlaylists = document.getElementById('channel-tab-playlists');
    const channelBatchBar = document.getElementById('channel-batch-bar');
    const channelSelectAll = document.getElementById('channel-select-all');
    const channelSelectedCount = document.getElementById('channel-selected-count');
    const channelQueueSelectedBtn = document.getElementById('channel-queue-selected-btn');
    const channelContentList = document.getElementById('channel-content-list');

    // Selection & Navigation State
    let currentSearchResults = [];
    const selectedSearchVideos = new Map();
    let currentChannel = null;
    let currentChannelTab = 'videos';
    const channelVideosCache = new Map();
    const channelPlaylistsCache = new Map();
    const selectedChannelVideos = new Map();

    // Close buttons
    if (closeSearchBtn) {
        closeSearchBtn.addEventListener('click', () => {
            searchResultsContainer.classList.add('hidden');
        });
    }

    if (closeChannelBtn) {
        closeChannelBtn.addEventListener('click', () => {
            searchResultsContainer.classList.add('hidden');
        });
    }

    if (channelBackBtn) {
        channelBackBtn.addEventListener('click', () => {
            if (channelDrilldownView) channelDrilldownView.classList.add('hidden');
            if (searchResultsView) searchResultsView.classList.remove('hidden');
        });
    }

    if (channelFilterToggle) {
        const toggleParent = channelFilterToggle.closest('.channel-filter-toggle');
        const updateToggleState = () => {
            if (toggleParent) {
                toggleParent.classList.toggle('active', channelFilterToggle.checked);
            }
        };

        channelFilterToggle.addEventListener('change', () => {
            updateToggleState();
            const currentQuery = urlInput.value.trim();
            if (currentQuery && !/^https?:\/\//i.test(currentQuery)) {
                if (searchResultsContainer && !searchResultsContainer.classList.contains('hidden')) {
                    performSearch(currentQuery);
                }
            }
        });

        updateToggleState();
    }

    // Generic Batch Queue Function
    async function queueBatch(items) {
        if (!items || items.length === 0) return false;
        const count = items.length;
        showMessage(`Queueing ${count} video${count !== 1 ? 's' : ''}...`, 'msg-info');

        try {
            const response = await fetch('/api/download', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    items: items.map(it => ({
                        id: it.id,
                        url: it.url,
                        title: it.title || 'Unknown Title',
                        thumbnail: it.thumbnail
                    }))
                })
            });

            const data = await response.json().catch(() => ({}));
            if (response.ok) {
                showMessage(`Successfully queued ${count} video${count !== 1 ? 's' : ''}!`, 'msg-success');
                scheduleNextPoll(0);
                return true;
            } else {
                showMessage(data.detail || 'Failed to queue videos', 'msg-error');
                return false;
            }
        } catch (err) {
            showMessage('Network error occurred while queueing videos', 'msg-error');
            return false;
        }
    }

    // Search Execution
    async function performSearch(query) {
        searchResultsContainer.classList.remove('hidden');
        if (searchResultsView) searchResultsView.classList.remove('hidden');
        if (channelDrilldownView) channelDrilldownView.classList.add('hidden');

        selectedSearchVideos.clear();
        updateSearchBatchUI();

        searchResultsList.innerHTML = `
            <div class="search-spinner">
                <svg viewBox="0 0 24 24" width="24" height="24" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round">
                    <line x1="12" y1="2" x2="12" y2="6"></line>
                    <line x1="12" y1="18" x2="12" y2="22"></line>
                    <line x1="4.93" y1="4.93" x2="7.76" y2="7.76"></line>
                    <line x1="16.24" y1="16.24" x2="19.07" y2="19.07"></line>
                    <line x1="2" y1="12" x2="6" y2="12"></line>
                    <line x1="18" y1="12" x2="22" y2="12"></line>
                    <line x1="4.93" y1="19.07" x2="7.76" y2="16.24"></line>
                    <line x1="16.24" y1="7.76" x2="19.07" y2="4.93"></line>
                </svg>
            </div>
        `;

        try {
            let searchUrl = `/api/search?q=${encodeURIComponent(query)}`;
            if (channelFilterToggle && channelFilterToggle.checked) {
                searchUrl += '&type=channel';
            }
            const response = await fetch(searchUrl);
            if (!response.ok) throw new Error('Search failed');
            const data = await response.json();
            
            searchResultsList.innerHTML = '';
            currentSearchResults = data.results || [];
            if (currentSearchResults.length === 0) {
                searchResultsList.innerHTML = '<div style="padding: 1.5rem; color: var(--text-secondary); text-align: center;">No results found</div>';
                return;
            }

            renderSearchResults(currentSearchResults);
        } catch (error) {
            searchResultsList.innerHTML = '<div style="padding: 1.5rem; color: var(--color-error); text-align: center;">Error performing search</div>';
        }
    }

    function renderSearchResults(items) {
        searchResultsList.innerHTML = '';
        items.forEach((item, index) => {
            const isChannel = item.type === 'channel';
            const itemId = item.id || item.url || `search-${index}`;
            const itemUrl = item.url || (item.id ? `https://www.youtube.com/watch?v=${item.id}` : '');
            
            const el = document.createElement('div');
            el.className = 'search-result-item';
            el.dataset.itemId = itemId;

            if (isChannel) {
                el.innerHTML = `
                    <div class="search-result-thumbnail-wrapper">
                        <img src="${escapeHtml(item.thumbnail)}" alt="" class="search-result-thumbnail channel-thumb" onerror="this.style.opacity=0.3">
                    </div>
                    <div class="search-result-info">
                        <div class="search-result-title">${escapeHtml(item.title)}</div>
                        <div class="search-result-meta">
                            <span class="search-result-badge">Channel</span>
                            <span>${escapeHtml(item.handle || item.channel || '')}</span>
                        </div>
                    </div>
                    <div class="search-result-actions">
                        <button type="button" class="channel-explore-btn" title="Browse Channel">
                            <span>Browse</span>
                            <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"></polyline></svg>
                        </button>
                    </div>
                `;

                // Clicking a channel opens the drill-down UI
                el.addEventListener('click', () => {
                    openChannelDrilldown(item);
                });
            } else {
                // Video result item with multi-select checkbox
                const isSelected = selectedSearchVideos.has(itemId);
                if (isSelected) el.classList.add('is-selected');

                el.innerHTML = `
                    <div class="search-result-checkbox-wrapper" title="Select for batch download">
                        <input type="checkbox" class="custom-checkbox search-item-cb" data-item-id="${escapeHtml(itemId)}" ${isSelected ? 'checked' : ''}>
                    </div>
                    <div class="search-result-thumbnail-wrapper">
                        <img src="${escapeHtml(item.thumbnail)}" alt="" class="search-result-thumbnail" onerror="this.style.opacity=0.3">
                        ${item.duration ? `<span class="search-result-duration">${escapeHtml(item.duration)}</span>` : ''}
                    </div>
                    <div class="search-result-info">
                        <div class="search-result-title">${escapeHtml(item.title)}</div>
                        <div class="search-result-meta">
                            ${item.channel ? `<span>${escapeHtml(item.channel)}</span>` : ''}
                        </div>
                    </div>
                    <div class="search-result-actions">
                        <button type="button" class="btn-item-queue" title="Queue Video">
                            <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
                            <span>Queue</span>
                        </button>
                    </div>
                `;

                const checkbox = el.querySelector('.search-item-cb');
                const queueBtn = el.querySelector('.btn-item-queue');

                const toggleSelect = () => {
                    if (selectedSearchVideos.has(itemId)) {
                        selectedSearchVideos.delete(itemId);
                        checkbox.checked = false;
                        el.classList.remove('is-selected');
                    } else {
                        selectedSearchVideos.set(itemId, {
                            id: item.id || itemId,
                            url: itemUrl,
                            title: item.title,
                            thumbnail: item.thumbnail
                        });
                        checkbox.checked = true;
                        el.classList.add('is-selected');
                    }
                    updateSearchBatchUI();
                };

                checkbox.addEventListener('click', (e) => {
                    e.stopPropagation();
                    toggleSelect();
                });

                el.querySelector('.search-result-checkbox-wrapper').addEventListener('click', (e) => {
                    e.stopPropagation();
                    toggleSelect();
                });

                queueBtn.addEventListener('click', async (e) => {
                    e.stopPropagation();
                    if (!itemUrl) return;
                    queueBtn.disabled = true;
                    queueBtn.innerHTML = `<span>Queueing...</span>`;
                    await queueUrl(itemUrl, false);
                    queueBtn.disabled = false;
                    queueBtn.innerHTML = `<svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg><span>Queued</span>`;
                    setTimeout(() => {
                        queueBtn.innerHTML = `<svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg><span>Queue</span>`;
                    }, 2000);
                });

                el.addEventListener('click', () => {
                    if (selectedSearchVideos.size > 0) {
                        toggleSelect();
                    } else {
                        if (itemUrl) queueUrl(itemUrl, false);
                    }
                });
            }

            searchResultsList.appendChild(el);
        });

        updateSearchBatchUI();
    }

    function updateSearchBatchUI() {
        if (!searchBatchBar) return;
        const count = selectedSearchVideos.size;
        if (searchSelectedCount) {
            searchSelectedCount.textContent = `${count} selected`;
        }

        const videoItems = currentSearchResults.filter(it => it.type !== 'channel');
        const totalVideos = videoItems.length;

        if (count > 0) {
            searchBatchBar.classList.remove('hidden');
            if (searchQueueSelectedBtn) {
                searchQueueSelectedBtn.disabled = false;
                searchQueueSelectedBtn.innerHTML = `
                    <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
                    <span>Queue Selected (${count})</span>
                `;
            }
        } else {
            searchBatchBar.classList.add('hidden');
            if (searchQueueSelectedBtn) {
                searchQueueSelectedBtn.disabled = true;
                searchQueueSelectedBtn.innerHTML = `
                    <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
                    <span>Queue Selected</span>
                `;
            }
        }

        if (searchSelectAll) {
            if (totalVideos > 0 && count === totalVideos) {
                searchSelectAll.checked = true;
                searchSelectAll.indeterminate = false;
            } else if (count > 0 && count < totalVideos) {
                searchSelectAll.checked = false;
                searchSelectAll.indeterminate = true;
            } else {
                searchSelectAll.checked = false;
                searchSelectAll.indeterminate = false;
            }
        }
    }

    if (searchSelectAll) {
        searchSelectAll.addEventListener('change', () => {
            const shouldSelect = searchSelectAll.checked;
            const videoItems = currentSearchResults.filter(it => it.type !== 'channel');
            
            selectedSearchVideos.clear();
            if (shouldSelect) {
                videoItems.forEach((item, index) => {
                    const itemId = item.id || item.url || `search-${index}`;
                    const itemUrl = item.url || (item.id ? `https://www.youtube.com/watch?v=${item.id}` : '');
                    selectedSearchVideos.set(itemId, {
                        id: item.id || itemId,
                        url: itemUrl,
                        title: item.title,
                        thumbnail: item.thumbnail
                    });
                });
            }

            const itemEls = searchResultsList.querySelectorAll('.search-result-item');
            itemEls.forEach(el => {
                const cb = el.querySelector('.search-item-cb');
                if (cb) {
                    cb.checked = shouldSelect;
                    if (shouldSelect) {
                        el.classList.add('is-selected');
                    } else {
                        el.classList.remove('is-selected');
                    }
                }
            });

            updateSearchBatchUI();
        });
    }

    if (searchQueueSelectedBtn) {
        searchQueueSelectedBtn.addEventListener('click', async () => {
            if (selectedSearchVideos.size === 0) return;
            const items = Array.from(selectedSearchVideos.values());
            searchQueueSelectedBtn.disabled = true;
            searchQueueSelectedBtn.textContent = 'Queueing...';

            const success = await queueBatch(items);
            if (success) {
                selectedSearchVideos.clear();
                updateSearchBatchUI();
                const itemEls = searchResultsList.querySelectorAll('.search-result-item');
                itemEls.forEach(el => {
                    const cb = el.querySelector('.search-item-cb');
                    if (cb) cb.checked = false;
                    el.classList.remove('is-selected');
                });
            } else {
                searchQueueSelectedBtn.disabled = false;
                updateSearchBatchUI();
            }
        });
    }

    // Channel Drilldown Logic
    function openChannelDrilldown(channel) {
        currentChannel = channel;
        if (searchResultsView) searchResultsView.classList.add('hidden');
        if (channelDrilldownView) channelDrilldownView.classList.remove('hidden');

        if (channelHeroTitle) channelHeroTitle.textContent = channel.title || 'Channel';
        if (channelHeroHandle) channelHeroHandle.textContent = channel.handle || channel.channel || '';
        if (channelHeroThumb) {
            if (channel.thumbnail) {
                channelHeroThumb.src = channel.thumbnail;
                channelHeroThumb.style.display = 'block';
            } else {
                channelHeroThumb.style.display = 'none';
            }
        }

        switchChannelTab('videos');
    }

    if (channelDownloadBtn) {
        channelDownloadBtn.addEventListener('click', () => {
            if (currentChannel && currentChannel.url) {
                urlInput.value = currentChannel.url;
                searchResultsContainer.classList.add('hidden');
                setActiveMode('channel');
                if (dateFromInput) dateFromInput.focus();
                showMessage(`Channel "${currentChannel.title || 'Channel'}" selected. Choose date range (optional) below and click Queue.`, 'msg-info');
            }
        });
    }

    if (channelTabVideos) {
        channelTabVideos.addEventListener('click', () => switchChannelTab('videos'));
    }

    if (channelTabPlaylists) {
        channelTabPlaylists.addEventListener('click', () => switchChannelTab('playlists'));
    }

    function switchChannelTab(tab) {
        currentChannelTab = tab;
        if (tab === 'videos') {
            if (channelTabVideos) {
                channelTabVideos.classList.add('active');
                channelTabVideos.setAttribute('aria-selected', 'true');
            }
            if (channelTabPlaylists) {
                channelTabPlaylists.classList.remove('active');
                channelTabPlaylists.setAttribute('aria-selected', 'false');
            }
            loadChannelVideos(currentChannel.url);
        } else {
            if (channelTabPlaylists) {
                channelTabPlaylists.classList.add('active');
                channelTabPlaylists.setAttribute('aria-selected', 'true');
            }
            if (channelTabVideos) {
                channelTabVideos.classList.remove('active');
                channelTabVideos.setAttribute('aria-selected', 'false');
            }
            if (channelBatchBar) channelBatchBar.classList.add('hidden');
            loadChannelPlaylists(currentChannel.url);
        }
    }

    async function loadChannelVideos(channelUrl) {
        selectedChannelVideos.clear();
        updateChannelBatchUI();

        if (channelVideosCache.has(channelUrl)) {
            renderChannelVideos(channelVideosCache.get(channelUrl));
            return;
        }

        channelContentList.innerHTML = `
            <div class="search-spinner">
                <svg viewBox="0 0 24 24" width="24" height="24" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round">
                    <line x1="12" y1="2" x2="12" y2="6"></line>
                    <line x1="12" y1="18" x2="12" y2="22"></line>
                    <line x1="4.93" y1="4.93" x2="7.76" y2="7.76"></line>
                    <line x1="16.24" y1="16.24" x2="19.07" y2="19.07"></line>
                    <line x1="2" y1="12" x2="6" y2="12"></line>
                    <line x1="18" y1="12" x2="22" y2="12"></line>
                    <line x1="4.93" y1="19.07" x2="7.76" y2="16.24"></line>
                    <line x1="16.24" y1="7.76" x2="19.07" y2="4.93"></line>
                </svg>
            </div>
        `;

        try {
            const response = await fetch(`/api/channel/videos?url=${encodeURIComponent(channelUrl)}`);
            if (!response.ok) throw new Error('Failed to fetch channel videos');
            const data = await response.json();
            const videos = data.videos || data.items || data.results || (Array.isArray(data) ? data : []);
            
            if (data.channel && channelHeroTitle) {
                channelHeroTitle.textContent = data.channel;
            }

            channelVideosCache.set(channelUrl, videos);
            renderChannelVideos(videos);
        } catch (err) {
            channelContentList.innerHTML = `
                <div class="channel-content-empty">
                    <p style="color: var(--color-error); margin-bottom: 0.75rem;">Failed to load channel videos</p>
                    <button type="button" class="btn-secondary" id="retry-channel-videos-btn">Retry</button>
                </div>
            `;
            const retryBtn = document.getElementById('retry-channel-videos-btn');
            if (retryBtn) retryBtn.addEventListener('click', () => loadChannelVideos(channelUrl));
        }
    }

    function renderChannelVideos(videos) {
        channelContentList.innerHTML = '';
        if (!videos || videos.length === 0) {
            channelContentList.innerHTML = '<div class="channel-content-empty">No videos found for this channel</div>';
            return;
        }

        videos.forEach((video, index) => {
            const videoId = video.id || video.url || `chan-vid-${index}`;
            const videoUrl = video.url || (video.id ? `https://www.youtube.com/watch?v=${video.id}` : '');
            const isSelected = selectedChannelVideos.has(videoId);

            const el = document.createElement('div');
            el.className = 'search-result-item';
            el.dataset.videoId = videoId;
            if (isSelected) el.classList.add('is-selected');

            el.innerHTML = `
                <div class="search-result-checkbox-wrapper" title="Select for batch download">
                    <input type="checkbox" class="custom-checkbox channel-item-cb" data-video-id="${escapeHtml(videoId)}" ${isSelected ? 'checked' : ''}>
                </div>
                <div class="search-result-thumbnail-wrapper">
                    <img src="${escapeHtml(video.thumbnail)}" alt="" class="search-result-thumbnail" onerror="this.style.opacity=0.3">
                    ${video.duration ? `<span class="search-result-duration">${escapeHtml(video.duration)}</span>` : ''}
                </div>
                <div class="search-result-info">
                    <div class="search-result-title">${escapeHtml(video.title)}</div>
                    <div class="search-result-meta">
                        ${video.views ? `<span>${escapeHtml(video.views)}</span>` : ''}
                        ${video.published ? `<span>• ${escapeHtml(video.published)}</span>` : ''}
                    </div>
                </div>
                <div class="search-result-actions">
                    <button type="button" class="btn-item-queue" title="Queue Video">
                        <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
                        <span>Queue</span>
                    </button>
                </div>
            `;

            const checkbox = el.querySelector('.channel-item-cb');
            const queueBtn = el.querySelector('.btn-item-queue');

            const toggleSelect = () => {
                if (selectedChannelVideos.has(videoId)) {
                    selectedChannelVideos.delete(videoId);
                    checkbox.checked = false;
                    el.classList.remove('is-selected');
                } else {
                    selectedChannelVideos.set(videoId, {
                        id: video.id || videoId,
                        url: videoUrl,
                        title: video.title,
                        thumbnail: video.thumbnail
                    });
                    checkbox.checked = true;
                    el.classList.add('is-selected');
                }
                updateChannelBatchUI();
            };

            checkbox.addEventListener('click', (e) => {
                e.stopPropagation();
                toggleSelect();
            });

            el.querySelector('.search-result-checkbox-wrapper').addEventListener('click', (e) => {
                e.stopPropagation();
                toggleSelect();
            });

            queueBtn.addEventListener('click', async (e) => {
                e.stopPropagation();
                if (!videoUrl) return;
                queueBtn.disabled = true;
                queueBtn.innerHTML = `<span>Queueing...</span>`;
                await queueUrl(videoUrl, false);
                queueBtn.disabled = false;
                queueBtn.innerHTML = `<svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg><span>Queued</span>`;
                setTimeout(() => {
                    queueBtn.innerHTML = `<svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg><span>Queue</span>`;
                }, 2000);
            });

            el.addEventListener('click', () => {
                if (selectedChannelVideos.size > 0) {
                    toggleSelect();
                } else {
                    if (videoUrl) queueUrl(videoUrl, false);
                }
            });

            channelContentList.appendChild(el);
        });

        updateChannelBatchUI();
    }

    function updateChannelBatchUI() {
        if (!channelBatchBar) return;
        const count = selectedChannelVideos.size;
        if (channelSelectedCount) {
            channelSelectedCount.textContent = `${count} selected`;
        }

        const currentVideos = channelVideosCache.get(currentChannel ? currentChannel.url : '') || [];
        const total = currentVideos.length;

        if (count > 0 && currentChannelTab === 'videos') {
            channelBatchBar.classList.remove('hidden');
            if (channelQueueSelectedBtn) {
                channelQueueSelectedBtn.disabled = false;
                channelQueueSelectedBtn.innerHTML = `
                    <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
                    <span>Queue Selected (${count})</span>
                `;
            }
        } else {
            channelBatchBar.classList.add('hidden');
            if (channelQueueSelectedBtn) {
                channelQueueSelectedBtn.disabled = true;
                channelQueueSelectedBtn.innerHTML = `
                    <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
                    <span>Queue Selected</span>
                `;
            }
        }

        if (channelSelectAll) {
            if (total > 0 && count === total) {
                channelSelectAll.checked = true;
                channelSelectAll.indeterminate = false;
            } else if (count > 0 && count < total) {
                channelSelectAll.checked = false;
                channelSelectAll.indeterminate = true;
            } else {
                channelSelectAll.checked = false;
                channelSelectAll.indeterminate = false;
            }
        }
    }

    if (channelSelectAll) {
        channelSelectAll.addEventListener('change', () => {
            const shouldSelect = channelSelectAll.checked;
            const currentVideos = channelVideosCache.get(currentChannel ? currentChannel.url : '') || [];

            selectedChannelVideos.clear();
            if (shouldSelect) {
                currentVideos.forEach((video, index) => {
                    const videoId = video.id || video.url || `chan-vid-${index}`;
                    const videoUrl = video.url || (video.id ? `https://www.youtube.com/watch?v=${video.id}` : '');
                    selectedChannelVideos.set(videoId, {
                        id: video.id || videoId,
                        url: videoUrl,
                        title: video.title,
                        thumbnail: video.thumbnail
                    });
                });
            }

            const itemEls = channelContentList.querySelectorAll('.search-result-item');
            itemEls.forEach(el => {
                const cb = el.querySelector('.channel-item-cb');
                if (cb) {
                    cb.checked = shouldSelect;
                    if (shouldSelect) {
                        el.classList.add('is-selected');
                    } else {
                        el.classList.remove('is-selected');
                    }
                }
            });

            updateChannelBatchUI();
        });
    }

    if (channelQueueSelectedBtn) {
        channelQueueSelectedBtn.addEventListener('click', async () => {
            if (selectedChannelVideos.size === 0) return;
            const items = Array.from(selectedChannelVideos.values());
            channelQueueSelectedBtn.disabled = true;
            channelQueueSelectedBtn.textContent = 'Queueing...';

            const success = await queueBatch(items);
            if (success) {
                selectedChannelVideos.clear();
                updateChannelBatchUI();
                const itemEls = channelContentList.querySelectorAll('.search-result-item');
                itemEls.forEach(el => {
                    const cb = el.querySelector('.channel-item-cb');
                    if (cb) cb.checked = false;
                    el.classList.remove('is-selected');
                });
            } else {
                channelQueueSelectedBtn.disabled = false;
                updateChannelBatchUI();
            }
        });
    }

    async function loadChannelPlaylists(channelUrl) {
        if (channelPlaylistsCache.has(channelUrl)) {
            renderChannelPlaylists(channelPlaylistsCache.get(channelUrl));
            return;
        }

        channelContentList.innerHTML = `
            <div class="search-spinner">
                <svg viewBox="0 0 24 24" width="24" height="24" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round">
                    <line x1="12" y1="2" x2="12" y2="6"></line>
                    <line x1="12" y1="18" x2="12" y2="22"></line>
                    <line x1="4.93" y1="4.93" x2="7.76" y2="7.76"></line>
                    <line x1="16.24" y1="16.24" x2="19.07" y2="19.07"></line>
                    <line x1="2" y1="12" x2="6" y2="12"></line>
                    <line x1="18" y1="12" x2="22" y2="12"></line>
                    <line x1="4.93" y1="19.07" x2="7.76" y2="16.24"></line>
                    <line x1="16.24" y1="7.76" x2="19.07" y2="4.93"></line>
                </svg>
            </div>
        `;

        try {
            const response = await fetch(`/api/channel/playlists?url=${encodeURIComponent(channelUrl)}`);
            if (!response.ok) throw new Error('Failed to fetch channel playlists');
            const data = await response.json();
            const playlists = data.playlists || data.items || data.results || (Array.isArray(data) ? data : []);

            channelPlaylistsCache.set(channelUrl, playlists);
            renderChannelPlaylists(playlists);
        } catch (err) {
            channelContentList.innerHTML = `
                <div class="channel-content-empty">
                    <p style="color: var(--color-error); margin-bottom: 0.75rem;">Failed to load channel playlists</p>
                    <button type="button" class="btn-secondary" id="retry-channel-playlists-btn">Retry</button>
                </div>
            `;
            const retryBtn = document.getElementById('retry-channel-playlists-btn');
            if (retryBtn) retryBtn.addEventListener('click', () => loadChannelPlaylists(channelUrl));
        }
    }

    function renderChannelPlaylists(playlists) {
        channelContentList.innerHTML = '';
        if (!playlists || playlists.length === 0) {
            channelContentList.innerHTML = '<div class="channel-content-empty">No playlists found for this channel</div>';
            return;
        }

        playlists.forEach((playlist, index) => {
            const plId = playlist.id || `chan-pl-${index}`;
            const plUrl = playlist.url || (playlist.id ? `https://www.youtube.com/playlist?list=${playlist.id}` : '');

            const el = document.createElement('div');
            el.className = 'search-result-item';
            el.innerHTML = `
                <div class="search-result-thumbnail-wrapper">
                    <img src="${escapeHtml(playlist.thumbnail)}" alt="" class="search-result-thumbnail" onerror="this.style.opacity=0.3">
                    ${playlist.video_count ? `
                        <span class="playlist-count-badge">
                            <svg viewBox="0 0 24 24" width="10" height="10" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m15 15 6 3-6 3v-6Z"></path><path d="M4 6h16"></path><path d="M4 12h16"></path><path d="M4 18h7"></path></svg>
                            ${escapeHtml(playlist.video_count)}
                        </span>
                    ` : ''}
                </div>
                <div class="search-result-info">
                    <div class="search-result-title">${escapeHtml(playlist.title)}</div>
                    <div class="search-result-meta">
                        <span class="search-result-badge">Playlist</span>
                        ${playlist.video_count ? `<span>${escapeHtml(playlist.video_count)}</span>` : ''}
                    </div>
                </div>
                <div class="search-result-actions">
                    <button type="button" class="btn-item-queue btn-item-monitor" title="Auto-Monitor Playlist for New Episodes">
                        <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14M5 12h14"></path></svg>
                        <span>Monitor</span>
                    </button>
                    <button type="button" class="btn-item-queue btn-item-queue-pl" title="Queue Playlist">
                        <svg viewBox="0 0 24 24" width="14" height="14" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>
                        <span>Queue</span>
                    </button>
                </div>
            `;

            const triggerPlaylist = () => {
                if (!plUrl) return;
                urlInput.value = plUrl;
                searchResultsContainer.classList.add('hidden');
                setActiveMode('playlist');
                form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
            };

            const monitorBtn = el.querySelector('.btn-item-monitor');
            if (monitorBtn) {
                monitorBtn.addEventListener('click', async (e) => {
                    e.stopPropagation();
                    if (!plUrl) return;
                    monitorBtn.disabled = true;
                    monitorBtn.innerHTML = '<span>Adding...</span>';
                    try {
                        const res = await fetch('/api/subscriptions', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ url: plUrl })
                        });
                        if (res.ok) {
                            monitorBtn.innerHTML = '<span>Monitored</span>';
                            showMessage(`Now auto-monitoring playlist "${playlist.title || 'Playlist'}"!`, 'msg-success');
                            fetchSubscriptions();
                        } else {
                            monitorBtn.disabled = false;
                            monitorBtn.innerHTML = '<span>Monitor</span>';
                        }
                    } catch {
                        monitorBtn.disabled = false;
                        monitorBtn.innerHTML = '<span>Monitor</span>';
                    }
                });
            }

            el.querySelector('.btn-item-queue-pl').addEventListener('click', (e) => {
                e.stopPropagation();
                triggerPlaylist();
            });

            el.addEventListener('click', () => {
                triggerPlaylist();
            });

            channelContentList.appendChild(el);
        });
    }

    form.addEventListener('submit', async (e) => {
        e.preventDefault();
        let url = urlInput.value.trim();
        const mode = getActiveMode();
        if (!url) return;

        // Auto-prefix protocol for common domain paste without scheme
        if (!/^https?:\/\//i.test(url)) {
            if (/^(www\.)?(youtube\.com|youtu\.be|tiktok\.com|vm\.tiktok\.com|vt\.tiktok\.com)\//i.test(url)) {
                url = 'https://' + url;
                urlInput.value = url;
            }
        }

        // If not a URL, perform a search instead
        if (!/^https?:\/\//i.test(url)) {
            performSearch(url);
            return;
        }

        submitBtn.disabled = true;

        if (mode === 'channel') {
            const dateFrom = dateFromInput.value ? dateFromInput.value.trim() : '';
            const dateTo = dateToInput.value ? dateToInput.value.trim() : '';

            if (dateFrom && dateTo && dateFrom > dateTo) {
                showMessage('From Date must be earlier than or equal to To Date.', 'msg-error');
                submitBtn.disabled = false;
                return;
            }

            let mediaTypes = [];
            if (mediaAll && mediaAll.checked) {
                mediaTypes = ['all'];
            } else {
                if (mediaVideos && mediaVideos.checked) mediaTypes.push('videos');
                if (mediaShorts && mediaShorts.checked) mediaTypes.push('shorts');
                if (mediaStreams && mediaStreams.checked) mediaTypes.push('streams');
                if (mediaTypes.length === 0) mediaTypes = ['all'];
            }

            const hasDateFilter = Boolean(dateFrom || dateTo);
            if (!hasDateFilter) {
                showMessage('Fetching all channel videos...', 'msg-info');
            } else {
                showMessage('Scanning channel date range with PID logarithmic search...', 'msg-info');
            }

            try {
                const response = await fetch('/api/channel-scan', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        url: url,
                        date_from: dateFrom || null,
                        date_to: dateTo || null,
                        media_types: mediaTypes
                    })
                });

                const data = await response.json().catch(() => ({}));

                if (response.ok) {
                    const isAllVideos = (!hasDateFilter) || (data.date_from === 'All time' && data.date_to === 'Present');
                    if (!data.count || data.count === 0) {
                        showMessage(isAllVideos ? 'No videos found for this channel.' : `No videos found between ${data.date_from} and ${data.date_to}.`, 'msg-info');
                        submitBtn.disabled = false;
                    } else {
                        modalTitle.textContent = data.channel_title ? `${data.channel_title} - ${isAllVideos ? 'All Videos' : 'Date Scan'}` : 'Channel Scan Results';
                        modalText.textContent = isAllVideos
                            ? `Found ${data.count} video${data.count !== 1 ? 's' : ''} (all videos). Queue all?`
                            : `Found ${data.count} video${data.count !== 1 ? 's' : ''} between ${data.date_from} and ${data.date_to}. Queue all?`;
                        pendingChannelItems = data.items;
                        pendingPlaylistUrl = null;
                        modal.classList.remove('hidden');
                        showMessage('', '');
                    }
                } else {
                    showMessage(data.detail || 'Failed to scan channel', 'msg-error');
                    submitBtn.disabled = false;
                }
            } catch (err) {
                showMessage('Network error while scanning channel', 'msg-error');
                submitBtn.disabled = false;
            }
        } else if (mode === 'playlist') {
            showMessage('Fetching playlist info...', 'msg-info');
            try {
                const infoRes = await fetch(`/api/playlist-info?url=${encodeURIComponent(url)}`);
                const infoData = await infoRes.json().catch(() => ({}));
                
                if (infoRes.ok) {
                    modalTitle.textContent = infoData.title || 'Playlist Details';
                    const count = infoData.count;
                    modalText.textContent = `This playlist contains ${count} video${count !== 1 ? 's' : ''}. Queue all?`;
                    
                    pendingPlaylistUrl = url;
                    pendingChannelItems = null;
                    modal.classList.remove('hidden');
                    showMessage('', '');
                } else {
                    showMessage(infoData.detail || 'Failed to fetch playlist info', 'msg-error');
                    submitBtn.disabled = false;
                }
            } catch (err) {
                showMessage('Network error while fetching playlist info', 'msg-error');
                submitBtn.disabled = false;
            }
        } else {
            await queueUrl(url, false);
            submitBtn.disabled = false;
        }
    });

    modalCancelBtn.addEventListener('click', () => {
        modal.classList.add('hidden');
        pendingPlaylistUrl = null;
        pendingChannelItems = null;
        submitBtn.disabled = false;
    });

    modalConfirmBtn.addEventListener('click', async () => {
        if (pendingChannelItems) {
            modalConfirmBtn.disabled = true;
            modalConfirmBtn.textContent = 'Queueing...';

            try {
                const response = await fetch('/api/download', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ items: pendingChannelItems })
                });

                const data = await response.json().catch(() => ({}));

                if (response.ok) {
                    const count = pendingChannelItems.length;
                    showMessage(`Successfully queued ${count} video${count !== 1 ? 's' : ''}!`, 'msg-success');
                    urlInput.value = '';
                    setActiveMode('single');
                    scheduleNextPoll(0);
                } else {
                    showMessage(data.detail || 'Failed to queue channel videos', 'msg-error');
                }
            } catch (err) {
                showMessage('Network error while queuing channel videos', 'msg-error');
            } finally {
                modal.classList.add('hidden');
                modalConfirmBtn.disabled = false;
                modalConfirmBtn.textContent = 'Queue All';
                pendingChannelItems = null;
                submitBtn.disabled = false;
            }
        } else if (pendingPlaylistUrl) {
            modalConfirmBtn.disabled = true;
            modalConfirmBtn.textContent = 'Queueing...';
            
            await queueUrl(pendingPlaylistUrl, true);
            
            modal.classList.add('hidden');
            modalConfirmBtn.disabled = false;
            modalConfirmBtn.textContent = 'Queue All';
            pendingPlaylistUrl = null;
            submitBtn.disabled = false;
        }
    });

    async function queueUrl(url, isPlaylist) {
        showMessage(isPlaylist ? 'Adding playlist to queue...' : 'Adding to queue...', 'msg-info');

        try {
            const response = await fetch('/api/download', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ url, is_playlist: isPlaylist })
            });

            const data = await response.json().catch(() => ({}));

            if (response.ok) {
                showMessage(isPlaylist ? 'Playlist parsing started! Videos will appear in queue shortly.' : 'Successfully added to queue!', 'msg-success');
                urlInput.value = '';
                setActiveMode('single');
                scheduleNextPoll(0);
            } else {
                showMessage(data.detail || 'Failed to add to queue', 'msg-error');
            }
        } catch (err) {
            showMessage('Network error occurred while adding to queue', 'msg-error');
        }
    }

    // Event delegation for cancel buttons
    document.body.addEventListener('click', async (e) => {
        if (e.target.classList.contains('btn-cancel')) {
            const taskId = e.target.dataset.taskId;
            if (!taskId) return;
            
            const btn = e.target;
            const originalText = btn.textContent;
            btn.textContent = 'Canceling...';
            btn.disabled = true;

            try {
                const response = await fetch(`/api/cancel/${taskId}`, { method: 'DELETE' });
                if (response.ok) {
                    scheduleNextPoll(0);
                } else {
                    console.error("Failed to cancel task");
                    btn.textContent = 'Failed';
                    setTimeout(() => { btn.textContent = originalText; btn.disabled = false; }, 2000);
                }
            } catch (err) {
                console.error("Error cancelling task", err);
                btn.textContent = 'Error';
                setTimeout(() => { btn.textContent = originalText; btn.disabled = false; }, 2000);
            }
        }
    });

    function showMessage(text, className) {
        formMessage.textContent = text;
        formMessage.className = className;
        
        if (className === 'msg-success' || className === 'msg-info') {
            setTimeout(() => {
                if (formMessage.textContent === text) {
                    formMessage.textContent = '';
                    formMessage.className = '';
                }
            }, 4000);
        }
    }

    async function updateStatus() {
        if (isPolling) return;
        isPolling = true;

        try {
            const response = await fetch('/api/status');
            if (response.status === 401) {
                enableLoginMode();
                return;
            }
            if (!response.ok) throw new Error('Network response was not ok');
            
            const data = await response.json();
            
            renderCurrent(data.current);
            renderQueued(data.queued);
            renderHistory(data.history);

            // Determine if there are active or queued tasks
            const activeTasksExist = !!data.current || (data.queued && data.queued.length > 0);
            
            // Adjust polling interval based on activity
            if (activeTasksExist) {
                currentPollInterval = basePollInterval;
            } else {
                currentPollInterval = Math.min(currentPollInterval * 1.5, maxPollInterval);
            }

        } catch (err) {
            console.error('Failed to fetch status', err);
            // On error, exponential backoff
            currentPollInterval = Math.min(currentPollInterval * 2, maxPollInterval);
        } finally {
            isPolling = false;
            scheduleNextPoll(currentPollInterval);
        }
    }

    function scheduleNextPoll(delay) {
        if (pollTimer) clearTimeout(pollTimer);
        pollTimer = setTimeout(updateStatus, delay);
    }

    function createTaskElement(task) {
        const div = document.createElement('div');
        div.className = 'task-item';
        
        const addedAt = new Date(task.added_at).toLocaleTimeString();
        
        let errorHtml = '';
        if (task.error) {
            errorHtml = `<div class="task-error">${escapeHtml(task.error)}</div>`;
        }

        const isPending = task.status === 'queued' || task.status === 'downloading' || task.status === 'retrying';
        
        let progressHtml = '';
        if (task.status === 'downloading' || task.status === 'retrying') {
            const progress = task.progress || 0;
            progressHtml = `
                <div class="progress-container">
                    <div class="progress-bar">
                        <div class="progress-fill" style="width: ${escapeHtml(progress)}%"></div>
                    </div>
                </div>
                <div class="task-stats">
                    <span>${escapeHtml(progress)}%</span>
                    <span>ETA: ${escapeHtml(task.eta) || 'Calculating...'}</span>
                </div>
            `;
        }

        const folderLabel = task.playlist_folder || task.playlist_title;
        const folderHtml = folderLabel ? `Folder: ${escapeHtml(folderLabel)} | ` : '';

        div.innerHTML = `
            <div class="task-header">
                <div style="flex: 1; overflow: hidden; padding-right: 1rem;">
                    <div class="task-title">${escapeHtml(task.title || 'Unknown Title')}</div>
                    <div class="task-url">${escapeHtml(task.url)}</div>
                </div>
                ${isPending ? `<button class="btn-cancel" data-task-id="${escapeHtml(task.id)}">Cancel</button>` : ''}
            </div>
            
            ${progressHtml}
            
            <div class="task-meta">
                <span class="status-indicator">
                    <div class="dot ${escapeHtml(task.status)}"></div>
                    ${escapeHtml(task.status).charAt(0).toUpperCase() + escapeHtml(task.status).slice(1)}
                </span>
                <span>${folderHtml}Size: ${escapeHtml(task.size) || 'Unknown'} | Added: ${addedAt}</span>
            </div>
            ${errorHtml}
        `;
        return div;
    }

    function renderCurrent(current) {
        const container = document.getElementById('current-task');
        container.innerHTML = '';
        if (current) {
            container.appendChild(createTaskElement(current));
        } else {
            container.innerHTML = '<p class="empty-state">No active downloads</p>';
        }
    }

    function renderQueued(queued) {
        const container = document.getElementById('queued-tasks');
        const count = document.getElementById('queue-count');
        
        container.innerHTML = '';
        count.textContent = queued ? queued.length : 0;
        
        if (queued && queued.length > 0) {
            queued.forEach(task => {
                container.appendChild(createTaskElement(task));
            });
        } else {
            container.innerHTML = '<p class="empty-state">Queue is empty</p>';
        }
    }

    function renderHistory(history) {
        const container = document.getElementById('history-tasks');
        container.innerHTML = '';
        
        if (history && history.length > 0) {
            history.forEach(task => {
                container.appendChild(createTaskElement(task));
            });
        } else {
            container.innerHTML = '<p class="empty-state">No history</p>';
        }
    }

    function escapeHtml(unsafe) {
        if (unsafe == null) return '';
        return String(unsafe)
             .replace(/&/g, "&amp;")
             .replace(/</g, "&lt;")
             .replace(/>/g, "&gt;")
             .replace(/"/g, "&quot;")
             .replace(/'/g, "&#039;");
    }

    // -----------------------------------------------------------------------
    // Authentication & Session Management
    // -----------------------------------------------------------------------

    async function checkAuthStatus() {
        try {
            const response = await fetch('/api/auth/status');
            const data = await response.json().catch(() => ({}));

            if (data.setup_required) {
                enableSetupMode();
                return false;
            } else if (!data.authenticated) {
                enableLoginMode();
                return false;
            } else {
                setAuthenticatedState(data.username);
                scheduleNextPoll(0);
                return true;
            }
        } catch (err) {
            enableLoginMode();
            return false;
        }
    }

    function enableSetupMode() {
        isSetupMode = true;
        stopPolling();
        if (accountBadgeBtn) accountBadgeBtn.classList.add('hidden');
        if (loginModalTitle) loginModalTitle.textContent = 'Welcome - Initial Setup';
        if (loginModalSubtitle) loginModalSubtitle.textContent = 'Create an administrator username and password to secure your instance.';
        if (loginSubmitBtn) loginSubmitBtn.textContent = 'Create Account & Sign In';
        if (loginPasswordInput) loginPasswordInput.setAttribute('autocomplete', 'new-password');
        showAuthError(loginErrorMsg, '');
        if (loginModal) loginModal.classList.remove('hidden');
        if (loginUsernameInput) loginUsernameInput.focus();
    }

    function enableLoginMode() {
        isSetupMode = false;
        stopPolling();
        if (accountBadgeBtn) accountBadgeBtn.classList.add('hidden');
        if (loginModalTitle) loginModalTitle.textContent = 'Authentication Required';
        if (loginModalSubtitle) loginModalSubtitle.textContent = 'Enter your credentials to manage downloads and playlists.';
        if (loginSubmitBtn) loginSubmitBtn.textContent = 'Log In';
        if (loginPasswordInput) loginPasswordInput.setAttribute('autocomplete', 'current-password');
        showAuthError(loginErrorMsg, '');
        if (loginModal) loginModal.classList.remove('hidden');
        if (loginUsernameInput) loginUsernameInput.focus();
    }

    function setAuthenticatedState(username) {
        currentUser = username || 'admin';
        if (accountUsername) accountUsername.textContent = currentUser;
        if (accountBadgeBtn) accountBadgeBtn.classList.remove('hidden');
        if (loginModal) loginModal.classList.add('hidden');
        if (loginPasswordInput) loginPasswordInput.value = '';
        showAuthError(loginErrorMsg, '');
    }

    function stopPolling() {
        if (pollTimer) {
            clearTimeout(pollTimer);
            pollTimer = null;
        }
        isPolling = false;
    }

    function showAuthError(element, text) {
        if (!element) return;
        if (!text) {
            element.textContent = '';
            element.classList.add('hidden');
        } else {
            element.textContent = text;
            element.classList.remove('hidden');
        }
    }

    function showAuthMessage(element, text, typeClass) {
        if (!element) return;
        if (!text) {
            element.textContent = '';
            element.className = 'auth-message hidden';
        } else {
            element.textContent = text;
            element.className = `auth-message ${typeClass}`;
        }
    }

    if (loginForm) {
        loginForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const username = loginUsernameInput ? loginUsernameInput.value.trim() : '';
            const password = loginPasswordInput ? loginPasswordInput.value : '';

            if (!username || !password) {
                showAuthError(loginErrorMsg, 'Username and password are required.');
                return;
            }

            if (loginSubmitBtn) {
                loginSubmitBtn.disabled = true;
                loginSubmitBtn.textContent = isSetupMode ? 'Creating Account...' : 'Signing In...';
            }
            showAuthError(loginErrorMsg, '');

            const endpoint = isSetupMode ? '/api/auth/setup' : '/api/auth/login';

            try {
                const response = await fetch(endpoint, {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ username, password })
                });

                const data = await response.json().catch(() => ({}));

                if (response.ok && data.success) {
                    setAuthenticatedState(data.username || username);
                    currentPollInterval = basePollInterval;
                    scheduleNextPoll(0);
                } else {
                    showAuthError(loginErrorMsg, data.detail || 'Authentication failed. Please verify your credentials.');
                }
            } catch (err) {
                showAuthError(loginErrorMsg, 'Network error during authentication. Please try again.');
            } finally {
                if (loginSubmitBtn) {
                    loginSubmitBtn.disabled = false;
                    loginSubmitBtn.textContent = isSetupMode ? 'Create Account & Sign In' : 'Log In';
                }
            }
        });
    }

    if (accountBadgeBtn) {
        accountBadgeBtn.addEventListener('click', () => {
            if (changePasswordForm) changePasswordForm.reset();
            showAuthMessage(changePassMsg, '', '');
            if (accountModal) accountModal.classList.remove('hidden');
            if (currentPasswordInput) currentPasswordInput.focus();
        });
    }

    if (accountModalCloseBtn) {
        accountModalCloseBtn.addEventListener('click', () => {
            if (accountModal) accountModal.classList.add('hidden');
            if (changePasswordForm) changePasswordForm.reset();
            showAuthMessage(changePassMsg, '', '');
        });
    }

    if (changePasswordForm) {
        changePasswordForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const currentPassword = currentPasswordInput ? currentPasswordInput.value : '';
            const newPassword = newPasswordInput ? newPasswordInput.value : '';
            const confirmPassword = confirmPasswordInput ? confirmPasswordInput.value : '';

            if (newPassword !== confirmPassword) {
                showAuthMessage(changePassMsg, 'New passwords do not match.', 'auth-error');
                return;
            }

            if (newPassword.length < 4) {
                showAuthMessage(changePassMsg, 'New password must be at least 4 characters long.', 'auth-error');
                return;
            }

            if (changePassSubmitBtn) {
                changePassSubmitBtn.disabled = true;
                changePassSubmitBtn.textContent = 'Updating...';
            }
            showAuthMessage(changePassMsg, '', '');

            try {
                const response = await fetch('/api/auth/change-password', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        current_password: currentPassword,
                        new_password: newPassword
                    })
                });

                const data = await response.json().catch(() => ({}));

                if (response.ok && data.success) {
                    showAuthMessage(changePassMsg, 'Password updated successfully!', 'auth-success');
                    changePasswordForm.reset();
                    setTimeout(() => {
                        if (accountModal) accountModal.classList.add('hidden');
                        showAuthMessage(changePassMsg, '', '');
                    }, 1400);
                } else {
                    showAuthMessage(changePassMsg, data.detail || 'Failed to update password.', 'auth-error');
                }
            } catch (err) {
                showAuthMessage(changePassMsg, 'Network error while updating password.', 'auth-error');
            } finally {
                if (changePassSubmitBtn) {
                    changePassSubmitBtn.disabled = false;
                    changePassSubmitBtn.textContent = 'Update Password';
                }
            }
        });
    }

    if (logoutBtn) {
        logoutBtn.addEventListener('click', async () => {
            try {
                await fetch('/api/auth/logout', { method: 'POST' });
            } catch (err) {
                console.error('Logout error:', err);
            }
            if (accountModal) accountModal.classList.add('hidden');
            enableLoginMode();
        });
    }

    // =========================================================================
    // Sidebar Navigation & Tab Switching
    // =========================================================================
    const navTabManual = document.getElementById('nav-tab-manual');
    const navTabAutomonitor = document.getElementById('nav-tab-automonitor');
    const viewManual = document.getElementById('view-manual');
    const viewAutomonitor = document.getElementById('view-automonitor');
    const subsActiveBadge = document.getElementById('subs-active-badge');

    function switchTab(tabName) {
        if (tabName === 'automonitor') {
            if (navTabAutomonitor) {
                navTabAutomonitor.classList.add('active');
                navTabAutomonitor.setAttribute('aria-selected', 'true');
            }
            if (navTabManual) {
                navTabManual.classList.remove('active');
                navTabManual.setAttribute('aria-selected', 'false');
            }
            if (viewAutomonitor) viewAutomonitor.classList.remove('hidden');
            if (viewManual) viewManual.classList.add('hidden');
            fetchSubscriptions();
        } else {
            if (navTabManual) {
                navTabManual.classList.add('active');
                navTabManual.setAttribute('aria-selected', 'true');
            }
            if (navTabAutomonitor) {
                navTabAutomonitor.classList.remove('active');
                navTabAutomonitor.setAttribute('aria-selected', 'false');
            }
            if (viewManual) viewManual.classList.remove('hidden');
            if (viewAutomonitor) viewAutomonitor.classList.add('hidden');
        }
    }

    if (navTabManual) {
        navTabManual.addEventListener('click', () => switchTab('manual'));
    }
    if (navTabAutomonitor) {
        navTabAutomonitor.addEventListener('click', () => switchTab('automonitor'));
    }

    // =========================================================================
    // Auto-Monitor Subscriptions Logic
    // =========================================================================
    const subscribeForm = document.getElementById('subscribe-form');
    const subscribeInput = document.getElementById('subscribe-input');
    const subscribeInterval = document.getElementById('subscribe-interval');
    const subscribeDayWrapper = document.getElementById('subscribe-day-wrapper');
    const subscribeDay = document.getElementById('subscribe-day');
    const subscribeSubmitBtn = document.getElementById('subscribe-submit-btn');

    if (subscribeInterval && subscribeDayWrapper) {
        subscribeInterval.addEventListener('change', () => {
            if (subscribeInterval.value === '604800') {
                subscribeDayWrapper.classList.remove('hidden');
            } else {
                subscribeDayWrapper.classList.add('hidden');
                if (subscribeDay) subscribeDay.value = '';
            }
        });
    }
    const subscribeMessage = document.getElementById('subscribe-message');
    const subscriptionsList = document.getElementById('subscriptions-list');
    const subscriptionsCount = document.getElementById('subscriptions-count');
    const refreshSubsBtn = document.getElementById('refresh-subs-btn');

    let subscriptionsData = [];

    function showSubscribeMessage(text, type = 'info') {
        if (!subscribeMessage) return;
        subscribeMessage.textContent = text;
        subscribeMessage.className = text ? (type === 'error' ? 'auth-message auth-error' : 'auth-message auth-success') : '';
        if (text) {
            setTimeout(() => {
                if (subscribeMessage.textContent === text) {
                    subscribeMessage.textContent = '';
                    subscribeMessage.className = '';
                }
            }, 5000);
        }
    }

    function formatTimeAgo(isoString) {
        if (!isoString) return 'Never checked';
        try {
            const date = new Date(isoString);
            const now = new Date();
            const diffSec = Math.floor((now - date) / 1000);
            if (diffSec < 10) return 'Just now';
            if (diffSec < 60) return `${diffSec}s ago`;
            const diffMin = Math.floor(diffSec / 60);
            if (diffMin < 60) return `${diffMin}m ago`;
            const diffHour = Math.floor(diffMin / 60);
            if (diffHour < 24) return `${diffHour}h ago`;
            return date.toLocaleDateString();
        } catch {
            return isoString;
        }
    }

    function renderSubscriptions() {
        if (!subscriptionsList) return;

        if (subscriptionsCount) {
            subscriptionsCount.textContent = subscriptionsData.length;
        }

        const activeCount = subscriptionsData.filter(s => s.enabled).length;
        if (subsActiveBadge) {
            if (activeCount > 0) {
                subsActiveBadge.textContent = activeCount;
                subsActiveBadge.classList.remove('hidden');
            } else {
                subsActiveBadge.classList.add('hidden');
            }
        }

        if (subscriptionsData.length === 0) {
            subscriptionsList.innerHTML = `
                <div class="empty-state">
                    No monitored creators or playlists yet. Add a YouTube channel, YouTube playlist, or TikTok creator URL above.
                </div>
            `;
            return;
        }

        subscriptionsList.innerHTML = '';
        subscriptionsData.forEach(sub => {
            const card = document.createElement('div');
            card.className = `sub-card ${sub.enabled ? 'active' : 'paused'}`;
            card.setAttribute('data-id', sub.id);

            const platform = (sub.platform || 'youtube').toLowerCase();
            const platformLabel = platform === 'tiktok' ? 'TikTok' : 'YouTube';
            const isPlaylist = sub.subscription_type === 'playlist' || Boolean(sub.playlist_id);
            const playlistBadgeHtml = isPlaylist ? `<span class="platform-badge playlist">Playlist</span>` : '';
            const folderMetaHtml = sub.playlist_folder
                ? `<span>•</span><span>Folder: ${escapeHtml(sub.playlist_folder)}</span>`
                : '';
            const statusLabel = sub.enabled ? 'Active' : 'Paused';
            const statusClass = sub.enabled ? 'active' : 'paused';
            let intervalLabel = '';
            if (sub.interval_seconds >= 604800 && sub.schedule_day) {
                const capDay = sub.schedule_day.charAt(0).toUpperCase() + sub.schedule_day.slice(1);
                intervalLabel = `Weekly (${escapeHtml(capDay)})`;
            } else if (sub.interval_seconds >= 604800) {
                intervalLabel = `Every ${Math.floor(sub.interval_seconds / 604800)}w`;
            } else if (sub.interval_seconds >= 86400) {
                intervalLabel = `Every ${Math.floor(sub.interval_seconds / 86400)}d`;
            } else if (sub.interval_seconds >= 3600) {
                intervalLabel = `Every ${Math.floor(sub.interval_seconds / 3600)}h`;
            } else if (sub.interval_seconds >= 60) {
                intervalLabel = `Every ${Math.floor(sub.interval_seconds / 60)}m`;
            } else {
                intervalLabel = `Every ${sub.interval_seconds}s`;
            }

            const avatarHtml = sub.avatar_url
                ? `<img class="sub-avatar" src="${escapeHtml(sub.avatar_url)}" alt="${escapeHtml(sub.title)}" onerror="this.outerHTML='<div class=\\'sub-avatar-fallback\\'>${escapeHtml((sub.title || 'C')[0])}</div>'">`
                : `<div class="sub-avatar-fallback">${escapeHtml((sub.title || 'C')[0])}</div>`;

            card.innerHTML = `
                <div class="sub-left">
                    ${avatarHtml}
                    <div class="sub-details">
                        <div class="sub-header-row">
                            <a class="sub-title" href="${escapeHtml(sub.url)}" target="_blank" rel="noopener noreferrer" title="${escapeHtml(sub.title)}">
                                ${escapeHtml(sub.title || 'Creator')}
                            </a>
                            <span class="platform-badge ${platform}">${platformLabel}</span>
                            ${playlistBadgeHtml}
                            <span class="status-badge ${statusClass}">${statusLabel}</span>
                        </div>
                        <div class="sub-meta">
                            <span>${intervalLabel.startsWith('Weekly') ? intervalLabel : `Every ${intervalLabel.replace(/^Every\s+/, '')}`}</span>
                            <span>•</span>
                            <span>Checked: <strong class="last-checked-label">${formatTimeAgo(sub.last_checked)}</strong></span>
                            <span>•</span>
                            <span>Seen: ${sub.seen_ids ? sub.seen_ids.length : 0} videos</span>
                            ${folderMetaHtml}
                        </div>
                    </div>
                </div>
                <div class="sub-actions">
                    <button type="button" class="btn-sub-action check-now-btn" data-id="${sub.id}" title="Check for new uploads now">
                        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 4v6h-6M1 20v-6h6"></path><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path></svg>
                        <span>Check Now</span>
                    </button>
                    <button type="button" class="btn-sub-action toggle-btn" data-id="${sub.id}" data-enabled="${sub.enabled}" title="${sub.enabled ? 'Pause monitoring' : 'Resume monitoring'}">
                        ${sub.enabled ? `
                            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="4" width="4" height="16"></rect><rect x="14" y="4" width="4" height="16"></rect></svg>
                            <span>Pause</span>
                        ` : `
                            <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>
                            <span>Resume</span>
                        `}
                    </button>
                    <button type="button" class="btn-sub-action btn-sub-danger delete-btn" data-id="${sub.id}" title="Delete subscription">
                        <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>
                        <span>Delete</span>
                    </button>
                </div>
            `;

            // Bind actions
            const checkNowBtn = card.querySelector('.check-now-btn');
            const toggleBtn = card.querySelector('.toggle-btn');
            const deleteBtn = card.querySelector('.delete-btn');

            if (checkNowBtn) {
                checkNowBtn.addEventListener('click', () => triggerCheck(sub.id, checkNowBtn));
            }
            if (toggleBtn) {
                toggleBtn.addEventListener('click', () => toggleSubscription(sub.id, !sub.enabled));
            }
            if (deleteBtn) {
                deleteBtn.addEventListener('click', () => deleteSubscription(sub.id));
            }

            subscriptionsList.appendChild(card);
        });
    }

    async function fetchSubscriptions() {
        try {
            const res = await fetch('/api/subscriptions');
            if (res.ok) {
                subscriptionsData = await res.json();
                renderSubscriptions();
            }
        } catch (err) {
            console.error('Failed to fetch subscriptions:', err);
        }
    }

    async function triggerCheck(subId, btnElement) {
        if (btnElement) {
            btnElement.disabled = true;
            btnElement.innerHTML = `
                <div class="loading-spinner" style="width:12px;height:12px;border-width:2px;margin:0;"></div>
                <span>Checking...</span>
            `;
        }
        try {
            const res = await fetch(`/api/subscriptions/${subId}/check`, { method: 'POST' });
            const data = await res.json();
            if (res.ok) {
                showSubscribeMessage(data.message || 'Check completed.', 'success');
                await fetchSubscriptions();
            } else {
                showSubscribeMessage(data.detail || 'Check failed.', 'error');
            }
        } catch (err) {
            showSubscribeMessage('Network error triggering check.', 'error');
        } finally {
            if (btnElement) {
                btnElement.disabled = false;
            }
        }
    }

    async function toggleSubscription(subId, enable) {
        try {
            const res = await fetch(`/api/subscriptions/${subId}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ enabled: enable })
            });
            if (res.ok) {
                await fetchSubscriptions();
            } else {
                const err = await res.json().catch(() => ({}));
                showSubscribeMessage(err.detail || 'Failed to update subscription.', 'error');
            }
        } catch (err) {
            showSubscribeMessage('Network error updating subscription.', 'error');
        }
    }

    async function deleteSubscription(subId) {
        if (!confirm('Are you sure you want to stop monitoring this creator?')) {
            return;
        }
        try {
            const res = await fetch(`/api/subscriptions/${subId}`, { method: 'DELETE' });
            if (res.ok) {
                showSubscribeMessage('Subscription deleted.', 'success');
                await fetchSubscriptions();
            } else {
                const err = await res.json().catch(() => ({}));
                showSubscribeMessage(err.detail || 'Failed to delete subscription.', 'error');
            }
        } catch (err) {
            showSubscribeMessage('Network error deleting subscription.', 'error');
        }
    }

    if (subscribeForm) {
        subscribeForm.addEventListener('submit', async (e) => {
            e.preventDefault();
            const urlVal = subscribeInput ? subscribeInput.value.trim() : '';
            if (!urlVal) return;

            const intervalVal = subscribeInterval && subscribeInterval.value ? parseInt(subscribeInterval.value, 10) : null;

            if (subscribeSubmitBtn) {
                subscribeSubmitBtn.disabled = true;
                subscribeSubmitBtn.innerHTML = `
                    <div class="loading-spinner" style="width:14px;height:14px;border-width:2px;margin:0;"></div>
                    <span>Adding...</span>
                `;
            }
            showSubscribeMessage('Extracting creator details...', 'info');

            try {
                const payload = { url: urlVal };
                if (intervalVal) payload.interval_seconds = intervalVal;
                if (intervalVal === 604800 && subscribeDay && subscribeDay.value) {
                    payload.schedule_day = subscribeDay.value;
                }

                const res = await fetch('/api/subscriptions', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(payload)
                });
                const data = await res.json().catch(() => ({}));

                if (res.ok) {
                    showSubscribeMessage(`Now monitoring "${data.title || urlVal}"!`, 'success');
                    if (subscribeInput) subscribeInput.value = '';
                    await fetchSubscriptions();
                } else {
                    showSubscribeMessage(data.detail || 'Failed to add subscription.', 'error');
                }
            } catch (err) {
                showSubscribeMessage('Network error adding subscription.', 'error');
            } finally {
                if (subscribeSubmitBtn) {
                    subscribeSubmitBtn.disabled = false;
                    subscribeSubmitBtn.innerHTML = `
                        <span>Monitor</span>
                        <svg viewBox="0 0 24 24" width="18" height="18" stroke="currentColor" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round" class="icon" aria-hidden="true"><path d="M12 5v14M5 12h14"></path></svg>
                    `;
                }
            }
        });
    }

    if (refreshSubsBtn) {
        refreshSubsBtn.addEventListener('click', fetchSubscriptions);
    }

    // Initial background load of subscriptions count for badge
    fetchSubscriptions();
});

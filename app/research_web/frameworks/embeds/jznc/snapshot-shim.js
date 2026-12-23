(function () {
  var origFetch = window.fetch.bind(window);
  var snapPromise = null;

  function loadSnaps() {
    if (!snapPromise) {
      snapPromise = origFetch('./snapshots.json')
        .then(function (r) {
          return r.ok ? r.json() : {};
        })
        .catch(function () {
          return {};
        });
    }
    return snapPromise;
  }

  var dates = new Set();
  var missing = false;
  function showStatus(hit) {
    if (!hit) missing = true;
    if (hit && hit.updatedAt) dates.add(hit.updatedAt.slice(0, 10));
    var notice = document.getElementById('snapshot-status');
    if (notice) notice.textContent = '离线历史快照（非实时） ' + Array.from(dates).sort().join('、') +
      (missing ? ' · 部分数据或所选年限缺失' : '');
  }

  function jsonResponse(payload, status) {
    return new Response(JSON.stringify(payload), {
      status: status || 200,
      headers: { 'Content-Type': 'application/json; charset=utf-8' },
    });
  }

  window.fetch = function (input, init) {
    try {
      var rawUrl = typeof input === 'string' ? input : input && input.url ? input.url : '';
      var parsed = new URL(rawUrl, window.location.href);
      var marker = '/api/fw/jznc/';
      var idx = parsed.pathname.indexOf(marker);
      if (idx !== -1) {
        var endpoint = parsed.pathname.slice(idx + marker.length).replace(/^\/+|\/+$/g, '');
        return loadSnaps().then(function (snaps) {
          var hit = null;
          if (endpoint === 'quotes') {
            hit = snaps['em:quotes'];
          } else if (endpoint === 'curve') {
            hit = snaps['fred:curve'];
          } else if (endpoint === 'kline') {
            var secid = parsed.searchParams.get('secid') || '';
            var years = parsed.searchParams.get('years') || '10';
            hit = snaps['em:kline:' + secid + ':' + years];
          } else if (endpoint === 'series') {
            var id = parsed.searchParams.get('id') || '';
            var sYears = parsed.searchParams.get('years') || '20';
            hit = snaps['fred:' + id + ':' + sYears];
          }
          showStatus(hit);
          if (hit) {
            return jsonResponse({ data: hit.data, updatedAt: hit.updatedAt, stale: true });
          }
          return jsonResponse({ data: [], updatedAt: null, stale: true }, 200);
        });
      }
    } catch (_err) {
      // fall through to native fetch
    }
    return origFetch(input, init);
  };
})();

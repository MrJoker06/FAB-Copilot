(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  root.FabAppState = api;
})(globalThis, () => {
  function createState() {
    return {
      dashboard: null, history: [], sessionId: null, sessionLibrary: [], sessionLibraryFilter: 'active', selectedLibrarySessionId: null,
      selectedSessionIds: new Set(), sessionBatchMode: false, sessionLibraryRequestId: 0, sessionLibraryPreviewRequestId: 0,
      pendingRenameSessionId: null, pendingDeleteSessionIds: [], toastTimer: null, activeView: 'dashboard', previousView: 'dashboard',
      streaming: false, chartPoints: [], activeStep: 'CVD', modelConfig: null, enterpriseContext: null,
      knowledgeDocuments: [], knowledgeIndexPromise: null,
      cases: [], casesPromise: null, capabilityCache: new Map(), capabilityController: null, capabilityRequestId: 0,
    };
  }

  return { createState };
});

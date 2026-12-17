// Keeps the last pair the reader loaded, so a refresh shows it again. A page cannot see where a chosen file is on
// disk, so the files themselves are stored, in this browser only (IndexedDB).
function withStore(mode, run) {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("viewer", 1);
    open.onupgradeneeded = () => open.result.createObjectStore("pair");
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const tx = open.result.transaction("pair", mode);
      const request = run(tx.objectStore("pair"));
      tx.oncomplete = () => { open.result.close(); resolve(request.result); };
      tx.onabort = tx.onerror = () => { open.result.close(); reject(tx.error); };
    };
  });
}

export const savePair = (pair) => withStore("readwrite", (s) => s.put(pair, "last"));
export const loadPair = () => withStore("readonly", (s) => s.get("last"));

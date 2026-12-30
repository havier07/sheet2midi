export interface SoundFontProvider {
  load(programs: readonly number[]): Promise<ArrayBuffer>
}

export interface CloudSoundFontProvider extends SoundFontProvider {
  loadProgram(program: number, percussion: boolean, signal?: AbortSignal): Promise<ArrayBuffer>
}

function cache(data?: ArrayBuffer): Promise<ArrayBuffer | undefined> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open('sheet2midi-fonts', 1)
    open.onupgradeneeded = () => open.result.createObjectStore('banks')
    open.onerror = () => reject(open.error)
    open.onblocked = () => reject(new Error('IndexedDB đang bận'))
    open.onsuccess = () => {
      const db = open.result
      const tx = db.transaction('banks', data ? 'readwrite' : 'readonly')
      const banks = tx.objectStore('banks')
      const req = data ? banks.put(data, 'local-v1') : banks.get('local-v1')
      tx.oncomplete = () => { db.close(); resolve(data ?? req.result) }
      tx.onabort = () => { db.close(); reject(tx.error) }
    }
  })
}

function valid(bank?: ArrayBuffer): bank is ArrayBuffer {
  if (!bank || bank.byteLength < 12) return false
  const view = new DataView(bank)
  return view.getUint32(0) === 0x52494646 && view.getUint32(8) === 0x7366626b &&
    view.getUint32(4, true) + 8 <= bank.byteLength
}

export class LocalSoundFontProvider implements SoundFontProvider {
  private bank?: Promise<ArrayBuffer>
  load(_programs: readonly number[]) {
    return this.bank ??= this.fetchBank().catch(error => { this.bank = undefined; throw error })
  }
  private async fetchBank() {
    const stored = await cache().catch(() => undefined)
    if (valid(stored)) return stored
    const banks=import.meta.env.PROD ? ['/alphatab/default.sf3'] :
      ['/soundfonts/default.sf3','/soundfonts/default.sf2','/alphatab/default.sf3']
    for (const url of banks) {
      try {
        const res = await fetch(url)
        if (!res.ok || res.headers.get('Content-Type')?.includes('text/html')) continue
        const bank = await res.arrayBuffer()
        if (!valid(bank)) continue
        void cache(bank).catch(() => undefined)
        return bank
      } catch { /* Try the other local format even when storage/network is unavailable. */ }
    }
    throw new Error('Thiếu SoundFont. Đặt default.sf3 hoặc default.sf2 trong public/soundfonts.')
  }
}
export const localFont = new LocalSoundFontProvider()

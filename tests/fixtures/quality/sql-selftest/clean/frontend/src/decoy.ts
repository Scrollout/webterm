// Synthetic self-test fixture (spec 001, T066): words that look like SQL but are not.
export async function decoys(url: string, el: HTMLElement) {
  await fetch(url, { method: 'DELETE' });
  if (el.tagName === 'SELECT') return "Delete host?";
  return ["Update available", "Select a file"];
}

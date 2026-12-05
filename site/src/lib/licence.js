// May a chart or table built from these registry series be offered as a download?
// Only if every one is `downloadable: true` in the registry (AGENTS.md hard rule 6: exchange
// index data, S&P Global PMI and data whose licence is still unverified are shown, never
// offered for download). No ids, no download: a component must say what its data come from.
import { catalogue } from "./data.js";

let flags;
export function canDownload(ids) {
  flags ??= new Map(catalogue().map((c) => [c.id, c.downloadable === true]));
  const list = [ids ?? []].flat().filter(Boolean);
  return list.length > 0 && list.every((id) => flags.get(id) === true);
}

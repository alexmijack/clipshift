// 1.2.105: is every translated text really in its own language? (a Chinese word once sat in the Japanese
// texts: "進階" where Japanese says "詳細設定"). Used by check-i18n.mjs on the app's 12 languages, the website's
// texts, the READMEs, the release notes and the notices in the Python code.
//
//   1. writing system: no Cyrillic in German, no kana in Chinese, no Persian letters in Arabic, ...
//   2. characters: Japanese only uses characters of the Japanese standard set (JIS X 0208), Chinese only
//      simplified ones (GB 2312): a traditional / simplified mix-up shows at once
//   3. letters: Latin languages only use their own accents ("ğ" in Spanish, "ã" in Polish ... are wrong)
//   4. words: Chinese words written with characters Japanese also has, and sentences whose little words
//      ("the", "ve", "el", "não" ...) belong to another language
const has = (re) => (s) => re.test(s);
const HAN = /\p{Script=Han}/u;
const KANA = /[\p{Script=Hiragana}\p{Script=Katakana}]/u;
const SCRIPTS = {
  Cyrillic: has(/\p{Script=Cyrillic}/u),
  Arabic: has(/\p{Script=Arabic}/u),
  Chinese: has(HAN),
  kana: has(KANA),
  Korean: has(/\p{Script=Hangul}/u),
  Greek: has(/\p{Script=Greek}/u),
  Hebrew: has(/\p{Script=Hebrew}/u),
};
const ALLOWED = { ru: ["Cyrillic"], ar: ["Arabic"], zh: ["Chinese"], ja: ["Chinese", "kana"] };

// every character of a double-byte character set, from the decoder that Node ships
function charset(label, rows, cells) {
  const out = new Set();
  const dec = new TextDecoder(label);
  for (let a = rows[0]; a <= rows[1]; a++)
    for (let b = cells[0]; b <= cells[1]; b++) {
      const c = dec.decode(new Uint8Array([a, b]));
      if (c.length === 1 && c !== "\uFFFD") out.add(c);
    }
  return out;
}
const JIS = charset("euc-jp", [0xb0, 0xf4], [0xa1, 0xfe]); // JIS X 0208 kanji
const GB = charset("gbk", [0xb0, 0xf7], [0xa1, 0xfe]); // GB 2312 (simplified Chinese)

// accents each Latin language may use (beyond a-z)
const LETTERS = {
  en: "é", tr: "çğıöşüâîû", es: "áéíóúüñ", pt: "áâãàçéêíóôõúü", de: "äöüßé", fr: "àâæçéèêëîïôœùûüÿ", hu: "áéíóöőúüű",
  pl: "ąćęłńóśźż",
};
const RU_OTHER = /[іїєґўђјљњћџ]/i; // Ukrainian, Belarusian, Serbian
const AR_OTHER = /[پچژگکیٹڈڑے]/; // Persian, Urdu

// Chinese words whose characters Japanese also has (the Japanese word is different)
const ZH_IN_JA = ["進階", "下載", "上傳", "視頻", "影片", "默認", "預設", "軟件", "軟體", "網絡", "網路", "信息", "資訊", "打開", "關閉",
  "點擊", "選擇", "設置", "帳號", "剪輯", "直播", "刪除", "保存到", "重試", "粗口", "中位数", "長视频"];

// little words that give a language away (only ones the listed neighbours don't share)
const WORDS = {
  en: "the and with your you this that from for are will have not when which",
  tr: "ve bir için ile bu olarak değil çok kadar sonra daha senin gibi",
  es: "el los las con una tus del cuando también está esto más pero sin",
  pt: "os não com uma você seu sua quando também está isso mais mas são ao dos das",
  de: "der die das und mit für nicht ist ein eine deine wenn auch auf wird sind",
  fr: "le les des avec pour une tes vous est dans quand aussi pas sur sont cette",
  hu: "az egy és nem hogy vagy csak ez még meg amikor lesz minden",
  pl: "się nie jest na dla twoje lub gdy są oraz przez tylko które jak",
};
const WORD_SETS = Object.fromEntries(Object.entries(WORDS).map(([k, v]) => [k, new Set(v.split(" "))]));
const LATIN = Object.keys(LETTERS);

// names and samples that stay as they are in every language
const KEEP = /https?:\/\/\S+|<[^>]+>|`[^`]*`|\{[^}]*\}|English|Türkçe|Español|Português|Deutsch|Français|Magyar|Русский|العربية|中文|日本語|Polski/g;

/** What is wrong with one text of a language: a list of short reasons ([] = fine). */
export function mixed(lang, text) {
  const s = String(text).replace(KEEP, " ");
  const out = [];
  for (const [name, test] of Object.entries(SCRIPTS)) if (!(ALLOWED[lang] ?? []).includes(name) && test(s)) out.push(`${name} writing`);
  if (lang === "ja" || lang === "zh") {
    const set = lang === "ja" ? JIS : GB;
    const odd = [...new Set([...s].filter((c) => HAN.test(c) && !/[々〇〆]/.test(c) && !set.has(c)))];
    if (odd.length) out.push(`not ${lang === "ja" ? "Japanese" : "simplified Chinese"}: ${odd.join(" ")}`);
  }
  if (lang === "ja") {
    const w = ZH_IN_JA.filter((x) => s.includes(x));
    if (w.length) out.push(`Chinese word: ${w.join(" ")}`);
  }
  if (lang === "ru" && RU_OTHER.test(s)) out.push("not a Russian letter");
  if (lang === "ar" && AR_OTHER.test(s)) out.push("not an Arabic letter (Persian / Urdu)");
  if (LETTERS[lang]) {
    const ok = new Set(LETTERS[lang]);
    const odd = [...new Set([...s.toLocaleLowerCase(lang === "tr" ? "tr" : "en").normalize("NFC")].filter((c) => /\p{Script=Latin}/u.test(c) && !/[a-zªº]/.test(c) && !ok.has(c)))];
    if (odd.length) out.push(`letters of another language: ${odd.join(" ")}`);
  }
  const words = s.toLocaleLowerCase(lang === "tr" ? "tr" : "en").match(/\p{L}+/gu) ?? [];
  const score = (l) => words.filter((x) => WORD_SETS[l].has(x)).length;
  const own = LETTERS[lang] ? score(lang) : 0;
  for (const l of LATIN) {
    if (l === lang) continue;
    const n = score(l);
    // at least 3 little words of the other language and clearly more than of its own
    if (n >= 3 && n >= own * 2 + 1 && (LETTERS[lang] || n * 3 >= words.length)) out.push(`reads like "${l}"`);
  }
  return out;
}

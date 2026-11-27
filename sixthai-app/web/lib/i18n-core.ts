import en from '../i18n/en.json';
import de from '../i18n/de.json';

export type Lang = 'en' | 'de';
export const LANGS: Lang[] = ['en', 'de'];
export const LANG_COOKIE = 'lang';

type Value = string | string[] | Record<string, unknown>[];
type Dict = Map<string, Value>;

function flatten(obj: unknown, prefix: string, out: Dict) {
  if (Array.isArray(obj)) {
    out.set(prefix, obj as Value);
    return;
  }
  if (obj && typeof obj === 'object') {
    for (const [k, v] of Object.entries(obj)) flatten(v, prefix ? `${prefix}.${k}` : k, out);
    return;
  }
  out.set(prefix, String(obj));
}

function build(src: unknown): Dict {
  const m: Dict = new Map();
  flatten(src, '', m);
  return m;
}

export const dictionaries: Record<Lang, Dict> = { en: build(en), de: build(de) };

export function isLang(v: unknown): v is Lang {
  return v === 'en' || v === 'de';
}

export function translate(lang: Lang, key: string, vars?: Record<string, string | number>): string {
  const v = dictionaries[lang].get(key) ?? dictionaries.en.get(key);
  if (typeof v !== 'string') return key;
  if (!vars) return v;
  return v.replace(/\{(\w+)\}/g, (_, name) => (name in vars ? String(vars[name]) : `{${name}}`));
}

export function translateList<T = string>(lang: Lang, key: string): T[] {
  const v = dictionaries[lang].get(key) ?? dictionaries.en.get(key);
  return Array.isArray(v) ? (v as T[]) : [];
}

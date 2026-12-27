/**
 * Return *raw* when it is a path on this site, or null. Rejects absolute and
 * protocol-relative URLs, including the slash-backslash form that browsers read as "//".
 */
export function safeRedirectPath(raw: string | null): string | null {
  if (!raw || !raw.startsWith('/') || raw.startsWith('//') || raw.startsWith('/\\')) {
    return null
  }
  return raw
}

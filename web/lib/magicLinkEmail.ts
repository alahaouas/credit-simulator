export interface Email {
  to: string
  subject: string
  text: string
  html: string
}

const COPY = {
  en: {
    subject: 'Your sign-in link',
    intro: 'Click the link below to sign in to Credit Simulator.',
    button: 'Sign in',
    note: (minutes: number) =>
      `The link works once and expires in ${minutes} minutes. If you did not ask for it, ignore this email.`,
  },
  fr: {
    subject: 'Votre lien de connexion',
    intro: 'Cliquez sur le lien ci-dessous pour vous connecter à Credit Simulator.',
    button: 'Se connecter',
    note: (minutes: number) =>
      `Ce lien fonctionne une seule fois et expire dans ${minutes} minutes. Si vous ne l’avez pas demandé, ignorez cet e-mail.`,
  },
}

/** *locale* comes from the browser: anything but "fr" gives English. */
export function magicLinkEmail(to: string, url: string, minutes: number, locale?: unknown): Email {
  const copy = COPY[locale === 'fr' ? 'fr' : 'en']
  const note = copy.note(minutes)
  const href = url.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;')
  return {
    to,
    subject: copy.subject,
    text: `${copy.intro}\n\n${url}\n\n${note}\n`,
    html:
      `<p>${copy.intro}</p>` +
      `<p><a href="${href}" style="display:inline-block;padding:12px 20px;border-radius:8px;` +
      `background:#000;color:#fff;text-decoration:none">${copy.button}</a></p>` +
      `<p style="color:#666;font-size:14px">${note}</p>`,
  }
}

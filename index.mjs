/**
 * dsh-research-agent — a DSH bundle that registers the bundled `deep-research` skill.
 *
 * The installed-mode skill entry is `dsh/SKILL.md`; the rest of the package is the
 * research-agent toolkit it stages into the user's workspace. The provider reads
 * the skill file on every lookup, so edits take effect without a restart.
 */
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

/** Bundle entry name; the patch inserts the same id, so both rows stay addressable. */
export const name = 'dsh-research-agent'

/** The skill registry is the only Host service this plugin needs. */
export const inject = ['skills']

const PACKAGE_ROOT = dirname(fileURLToPath(import.meta.url))
const SKILL_FILE = join(PACKAGE_ROOT, 'dsh', 'SKILL.md')
const PROVIDER = 'dsh-research-agent'
const SOURCE = 'bundled'
const RANK = 600
const INVOCATION = { modelInvocable: true, userInvocable: true }
const SKILL_NAME_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/

/**
 * Parse the scalar frontmatter used by SKILL.md (`key: value`).
 * @param {string} text - raw file contents.
 * @returns {{ attrs: Record<string, string>, body: string }} parsed parts.
 */
export function parseFrontmatter(text) {
  const clean = String(text).replace(/^\uFEFF/, '')
  const match = /^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/.exec(clean)
  if (!match) return { attrs: {}, body: clean }

  /** @type {Record<string, string>} */
  const attrs = {}
  for (const line of match[1].split(/\r?\n/)) {
    const pair = /^([A-Za-z0-9_-]+)\s*:\s*(.*)$/.exec(line)
    if (!pair) continue
    let value = pair[2].trim()
    const quoted =
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    if (quoted && value.length >= 2) value = value.slice(1, -1)
    attrs[pair[1]] = value
  }
  return { attrs, body: clean.slice(match[0].length) }
}

/** Read the bundled skill file; returns parsed attributes and body. */
function readSkill() {
  return parseFrontmatter(readFileSync(SKILL_FILE, 'utf8'))
}

/**
 * Create the bundled skill provider registered on `ctx.skills`.
 * @param {(message: string) => void} [warn] - warning sink.
 * @returns {{ name: string, list: Function, get: Function }} the provider.
 */
export function createProvider(warn = () => {}) {
  return {
    name: PROVIDER,

    /** @param {{ signal?: AbortSignal }} [lookup] - lookup options. */
    async list(lookup) {
      if (lookup?.signal?.aborted) return []
      let parsed
      try {
        parsed = readSkill()
      } catch (error) {
        warn(`cannot read ${SKILL_FILE}: ${error.message}`)
        return []
      }
      const skillName = String(parsed.attrs.name || '').trim()
      const description = String(parsed.attrs.description || '').trim()
      if (!SKILL_NAME_RE.test(skillName)) {
        warn(`skipping bundled skill: name must be kebab-case, got ${JSON.stringify(parsed.attrs.name)}`)
        return []
      }
      if (!description) {
        warn(`skipping ${skillName}: description is required`)
        return []
      }
      return [{
        name: skillName,
        description,
        invocation: INVOCATION,
        source: SOURCE,
        provider: PROVIDER,
        path: SKILL_FILE,
        resourceBase: { kind: 'directory', path: PACKAGE_ROOT },
        rank: RANK,
        locator: SKILL_FILE,
      }]
    },

    /** @param {object} candidate - candidate from `list`. @param {{ signal?: AbortSignal }} [lookup] - lookup options. */
    async get(candidate, lookup) {
      if (lookup?.signal?.aborted) return undefined
      let parsed
      try {
        parsed = readSkill()
      } catch (error) {
        warn(`cannot load ${candidate?.name}: ${error.message}`)
        return undefined
      }
      return { ...candidate, content: parsed.body.replace(/^\s*\n/, '') }
    },
  }
}

/** Register the bundled skill provider. */
export function apply(ctx) {
  const warn = (message) => {
    try {
      const logger = typeof ctx?.logger === 'function' ? ctx.logger(PROVIDER) : ctx?.logger
      if (logger && typeof logger.warn === 'function') {
        logger.warn(message)
        return
      }
    } catch {
      /* fall through to the console */
    }
    try {
      console.warn(`[${PROVIDER}] ${message}`)
    } catch {
      /* nothing left to report to */
    }
  }

  ctx.effect(
    () => ctx.skills.registerProvider(() => createProvider(warn)),
    'dsh-research-agent: register deep-research skill',
  )
}

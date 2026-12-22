#!/usr/bin/env node
// Harness dei workflow del Workflow tool: compilazione e dry-run con agenti finti.
//
// Uso:
//   node workflow-harness.mjs check <file...>
//   node workflow-harness.mjs dry-run <file> --args <json|path> --responses <json|path> [--calls <path>]
//
// Gli script di workflow girano dentro una funzione async: hanno un `return` al livello
// piu' alto e un `export const meta`. `node --check` li rifiuta, quindi qui il primo
// `export const meta` diventa `const meta` e il corpo si compila con AsyncFunction.
// Nessuna dipendenza: solo la libreria standard di Node.

import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'

const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor
const PARAMS = ['args', 'agent', 'parallel', 'pipeline', 'phase', 'log', 'budget', 'workflow']
const META_EXPORT = /^(\s*)export\s+const\s+meta\b/m

function compileBody(source) {
  const body = source.replace(META_EXPORT, '$1const meta')
  return new AsyncFunction(...PARAMS, body)
}

function readText(file) {
  const text = readFileSync(file, 'utf8')
  return text.charCodeAt(0) === 0xFEFF ? text.slice(1) : text
}

function check(files) {
  if (!files.length) {
    process.stderr.write('check: nessun file indicato\n')
    return 2
  }
  let failed = 0
  for (const file of files) {
    try {
      compileBody(readText(file))
      process.stdout.write(`OK ${file}\n`)
    } catch (err) {
      failed += 1
      const msg = String(err && err.message ? err.message : err).split('\n')[0]
      process.stdout.write(`FAIL ${file}: ${msg}\n`)
    }
  }
  return failed ? 1 : 0
}

// `--args` e `--responses` accettano JSON in linea oppure il path di un file JSON.
function loadJson(value, flag) {
  const text = value.trim()
  const raw = text.startsWith('{') || text.startsWith('[') ? text : readText(resolve(value))
  try {
    return JSON.parse(raw)
  } catch (err) {
    throw new Error(`${flag}: JSON non valido (${err.message})`)
  }
}

function parseFlags(argv) {
  const flags = {}
  for (let i = 0; i < argv.length; i += 1) {
    const key = argv[i]
    if (!key.startsWith('--') || i + 1 >= argv.length) throw new Error(`argomento non valido: ${key}`)
    flags[key.slice(2)] = argv[i + 1]
    i += 1
  }
  return flags
}

// Budget finto. Nel Workflow tool `budget.spent()` conta l'INTERO turno (loop principale e tutti i workflow): uno
// script che vuole i propri token legge il contatore all'avvio e riporta la differenza. Il finto lo permette:
// parte da SPENT_BASE (quanto il turno aveva gia' speso prima dello script) e cresce di AGENT_TOKENS a ogni
// chiamata ad `agent()`, cosi' una differenza corretta vale AGENT_TOKENS * (numero di agenti lanciati).
const SPENT_BASE = 1000
const AGENT_TOKENS = 250

function makeStubs(responses, calls) {
  const rules = (responses && Array.isArray(responses.responses)) ? responses.responses : []
  const compiled = rules.map(r => ({ re: new RegExp(r.match), value: r.value }))
  let spent = SPENT_BASE

  const agent = async (prompt, opts = {}) => {
    spent += AGENT_TOKENS
    const label = opts.label === undefined ? '' : String(opts.label)
    calls.push({
      label,
      phase: opts.phase === undefined ? null : opts.phase,
      model: opts.model === undefined ? null : opts.model,
      agentType: opts.agentType === undefined ? null : opts.agentType,
      schema: opts.schema !== undefined,
      prompt,
    })
    const hit = compiled.find(r => r.re.test(label))
    return hit && hit.value !== undefined ? structuredClone(hit.value) : null
  }
  const parallel = thunks => Promise.all(thunks.map(t => Promise.resolve().then(t).catch(() => null)))
  // Ogni item scorre i suoi stadi in sequenza; un'eccezione porta l'item a null e salta il resto.
  const pipeline = (items, ...stages) => Promise.all(items.map(async (item, index) => {
    try {
      let prev = item
      for (const stage of stages) prev = await stage(prev, item, index)
      return prev
    } catch {
      return null
    }
  }))
  const phase = title => process.stderr.write(`[phase] ${title}\n`)
  const log = msg => process.stderr.write(`[log] ${msg}\n`)
  const budget = { total: null, spent: () => spent, remaining: () => Infinity }
  const workflow = async () => null
  return { agent, parallel, pipeline, phase, log, budget, workflow }
}

async function dryRun(file, argv) {
  const flags = parseFlags(argv)
  if (!file || flags.args === undefined || flags.responses === undefined) {
    process.stderr.write('uso: dry-run <file> --args <json|path> --responses <json|path> [--calls <path>]\n')
    return 2
  }
  const args = loadJson(flags.args, '--args')
  const responses = loadJson(flags.responses, '--responses')
  const calls = []
  const stubs = makeStubs(responses, calls)
  const fn = compileBody(readText(file))
  const value = await fn(args, stubs.agent, stubs.parallel, stubs.pipeline, stubs.phase, stubs.log, stubs.budget, stubs.workflow)
  if (flags.calls) writeFileSync(flags.calls, JSON.stringify(calls, null, 2) + '\n', 'utf8')
  process.stdout.write(JSON.stringify(value === undefined ? null : value) + '\n')
  return 0
}

async function main(argv) {
  const [command, ...rest] = argv
  if (command === 'check') return check(rest)
  if (command === 'dry-run') return dryRun(rest[0], rest.slice(1))
  process.stderr.write('uso: workflow-harness.mjs check <file...> | dry-run <file> --args <json> --responses <json>\n')
  return 2
}

main(process.argv.slice(2)).then(
  code => { process.exitCode = code },
  err => {
    process.stderr.write(`ERRORE: ${err && err.stack ? err.stack : err}\n`)
    process.exitCode = 1
  },
)

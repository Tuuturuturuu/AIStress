// Soft accent colors per model family (llama, qwen, gemma…), for the small monogram
// tiles and thin accent strips on the Models and Profile pages. Each `fg` clears WCAG AA
// (4.5:1) on its `bg` and on white; `dot` clears 3:1 on white (graphics only). Families
// that are not recognized fall back to the neutral gray tone.

const FAMILIES = {
  llama: { label: 'Llama', fg: '#1d5bd0', bg: '#ecf2fe', border: '#bed4fb', dot: '#276ef1' },
  qwen: { label: 'Qwen', fg: '#8a2f9e', bg: '#f8eefa', border: '#e6c5ee', dot: '#ae3ec9' },
  google: { label: 'Gemma', fg: '#24743a', bg: '#eaf5ec', border: '#bfe0c6', dot: '#2f9e44' },
  deepseek: { label: 'DeepSeek', fg: '#3949c0', bg: '#eef0fd', border: '#c9d2fb', dot: '#4c6ef5' },
  mistral: { label: 'Mistral', fg: '#a8440c', bg: '#fcefe6', border: '#f6cdb3', dot: '#e8590c' },
  phi: { label: 'Phi', fg: '#80530a', bg: '#faf3e3', border: '#ead5ad', dot: '#b7791f' },
  openai: { label: 'OpenAI', fg: '#b0245a', bg: '#fcedf2', border: '#f3c2d3', dot: '#d6336c' },
  claude: { label: 'Claude', fg: '#9a4a22', bg: '#f9efe9', border: '#edcdbb', dot: '#c4622d' },
  embedding: { label: 'Embedding', fg: '#0a6573', bg: '#e9f4f6', border: '#b6dae0', dot: '#0c8599' },
  other: { label: 'Other', fg: '#4a4a4a', bg: '#f1f1f1', border: '#e0e0e0', dot: '#8a8a8a' },
}

// First match wins, so more specific names come first.
const MATCHERS = [
  ['deepseek', /deepseek/],
  ['qwen', /qwen|qwq/],
  ['google', /gemma|gemini|google/],
  ['llama', /llama|meta\b/],
  ['mistral', /mistral|mixtral|codestral|ministral|pixtral/],
  ['phi', /\bphi|microsoft/],
  ['openai', /gpt|openai/],
  ['claude', /claude|anthropic/],
  ['embedding', /embed|nomic|bge|minilm/],
]

// Family key for a model row from the API (uses family, name and provider).
export function modelFamilyKey(model) {
  const text = [model?.family, model?.name, model?.runtime_model_name, model?.model_name, model?.provider]
    .filter(Boolean)
    .join(' ')
    .toLowerCase()
    // "Ollama" is the runtime, not the Llama family.
    .replace(/ollama/g, ' ')
  const match = MATCHERS.find(([, pattern]) => pattern.test(text))
  return match ? match[0] : 'other'
}

export function modelFamilyColors(model) {
  return FAMILIES[modelFamilyKey(model)]
}

// CSS custom properties for inline `style`: --fam-fg, --fam-bg, --fam-border, --fam-dot.
export function modelFamilyCssVars(model) {
  const { fg, bg, border, dot } = modelFamilyColors(model)
  return { '--fam-fg': fg, '--fam-bg': bg, '--fam-border': border, '--fam-dot': dot }
}

// One-letter monogram from the model's display name.
export function modelMonogram(model) {
  const name = String(model?.name ?? model?.model_name ?? '')
  const letter = name.match(/[a-z0-9]/i)
  return letter ? letter[0].toUpperCase() : '?'
}

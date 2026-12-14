import { modelFamilyCssVars, modelMonogram } from './modelFamilies.js'
import './ModelFamilyMark.css'

// Small rounded monogram tinted with the model family's color. Decorative only: the
// model name always sits next to it.
export default function ModelFamilyMark({ model, size = 'md', className = '' }) {
  return (
    <span
      className={`family-mark family-mark--${size} ${className}`.trim()}
      style={modelFamilyCssVars(model)}
      aria-hidden="true"
    >
      {modelMonogram(model)}
    </span>
  )
}

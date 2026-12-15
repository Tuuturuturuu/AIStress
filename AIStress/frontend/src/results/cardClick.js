// Lets a whole card (a metric card, a finding, a use case…) open its side panel on click,
// without stealing clicks from what is inside it: buttons ("Table", "Details"), links
// (sources) and the focusable marks of the charts keep working as before. Keyboard users
// open the panel with the card's own DetailsButton.

const INTERACTIVE = 'a, button, input, select, textarea, label, [role="button"], [tabindex]'

export function openOnCardClick(onOpen) {
  return (event) => {
    const inner = event.target.closest(INTERACTIVE)
    if (inner && inner !== event.currentTarget && event.currentTarget.contains(inner)) return
    // The user is selecting text, not clicking.
    if (window.getSelection()?.toString()) return
    onOpen()
  }
}

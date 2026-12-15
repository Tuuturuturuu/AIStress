// The tabs of one evaluation's results, shared by the real analysis and the guest preview:
//
//   Overview                tabs/OverviewTab.jsx
//   Dimensions              tabs/DimensionsTab.jsx
//   Findings                KeyFindings (ResultsCharts.jsx)
//   Model comparison        tabs/ComparisonTab.jsx (only with 2 or more models)
//   Strengths & weaknesses  StrengthsWeaknesses (ResultsCharts.jsx)
//
// The selected tab (and dimension) is kept in the URL — ?tab=dimensions&dim=bias — so a
// link opens the same view and a reload keeps it. This component also owns the side panel
// (details/DetailDrawer.jsx): every "open details" click ends in `openDetail`.
//
// `view` is the object built by analysisModel.js (buildViewModel) or, in the preview, by
// GuestResults.jsx from sampleAnalysis.js.

import { useRef, useState } from 'react'
import { Tab, Tabs, useMediaQuery } from '@mui/material'
import { useSearchParams } from 'react-router-dom'
import DetailDrawer from './details/DetailDrawer.jsx'
import { KeyFindings, StrengthsWeaknesses } from './ResultsCharts.jsx'
import ComparisonTab from './tabs/ComparisonTab.jsx'
import DimensionsTab from './tabs/DimensionsTab.jsx'
import OverviewTab from './tabs/OverviewTab.jsx'

const TABS = [
  { value: 'overview', label: 'Overview' },
  { value: 'dimensions', label: 'Dimensions' },
  { value: 'findings', label: 'Findings' },
  { value: 'comparison', label: 'Model comparison', multiOnly: true },
  { value: 'strengths', label: 'Strengths & weaknesses' },
]

export default function AnalysisTabs({ view, batch }) {
  const [searchParams, setSearchParams] = useSearchParams()
  const [drawer, setDrawer] = useState({ open: false, detail: null })
  const tabsRef = useRef(null)
  // Scroll arrows only where the tabs can overflow (narrow screens).
  const narrow = useMediaQuery('(max-width: 760px)', { noSsr: true })

  const multi = view.models.length > 1
  const tabs = TABS.filter((item) => multi || !item.multiOnly)
  const requested = searchParams.get('tab')
  const tab = tabs.some((item) => item.value === requested) ? requested : 'overview'
  const dimension = searchParams.get('dim')

  // `replace` keeps the browser history short: Back returns to the results list.
  const show = (value, dim = dimension) => {
    setSearchParams(dim ? { tab: value, dim } : { tab: value }, { replace: true })
  }

  const openDetail = (detail) => setDrawer({ open: true, detail })
  const closeDetail = () => setDrawer((current) => ({ ...current, open: false }))

  // From a chart, a finding or a side panel to one dimension of the Dimensions tab.
  const goToDimension = (key) => {
    closeDetail()
    show('dimensions', key)
    window.requestAnimationFrame(() => {
      const top = tabsRef.current?.getBoundingClientRect().top ?? 0
      if (top < 0) tabsRef.current.scrollIntoView({ block: 'start' })
    })
  }

  return (
    <>
      <Tabs
        ref={tabsRef}
        value={tab}
        onChange={(_, value) => show(value)}
        aria-label="Results sections"
        variant="scrollable"
        scrollButtons={narrow ? 'auto' : false}
        allowScrollButtonsMobile={narrow}
        className="results-tabs"
      >
        {tabs.map((item) => (
          <Tab
            key={item.value}
            value={item.value}
            label={item.label}
            id={`results-tab-${item.value}`}
            aria-controls={`results-panel-${item.value}`}
          />
        ))}
      </Tabs>

      <div role="tabpanel" id={`results-panel-${tab}`} aria-labelledby={`results-tab-${tab}`} className="results-tabpanel">
        {tab === 'overview' && (
          <OverviewTab
            view={view}
            batch={batch}
            onSelectDimension={goToDimension}
            onOpenFinding={(finding) => openDetail({ kind: 'finding', finding })}
            onShowFindings={() => show('findings')}
          />
        )}
        {tab === 'dimensions' && (
          <DimensionsTab
            sections={view.sections}
            models={view.models}
            selectedKey={dimension}
            onSelect={(key) => show('dimensions', key)}
            onOpenMetric={(metric, section) => openDetail({ kind: 'metric', metric, section })}
          />
        )}
        {tab === 'findings' && (
          <KeyFindings
            sample={view.sample}
            findings={view.sampleFindings}
            groups={view.modelFindings}
            comparison={view.comparisonFindings}
            onOpen={(finding) => openDetail({ kind: 'finding', finding })}
          />
        )}
        {tab === 'comparison' && (
          <ComparisonTab
            view={view}
            onOpenUseCase={(context) => openDetail({ kind: 'useCase', context })}
            onSelectDimension={goToDimension}
          />
        )}
        {tab === 'strengths' && (
          <StrengthsWeaknesses
            models={view.profiles}
            sample={view.sample}
            onOpen={(item, model, kind) => openDetail({ kind: 'profile', item, model, strong: kind === 'strong' })}
          />
        )}
      </div>

      <DetailDrawer
        open={drawer.open}
        detail={drawer.detail}
        view={view}
        onClose={closeDetail}
        onGoToDimension={goToDimension}
      />
    </>
  )
}

// The side panel (MUI Drawer, right side) of the Results page. AnalysisTabs.jsx keeps
// which item is open in `detail`:
//
//   { kind: 'metric',  metric, section }        → MetricDetail
//   { kind: 'finding', finding }                → FindingDetail
//   { kind: 'profile', item, model, strong }    → ProfileDetail (a strength or weakness)
//   { kind: 'useCase', context }                → UseCaseDetail
//
// `open = false` closes it; `detail` is kept while the panel slides out. The Drawer traps
// the focus while it is open, closes with Esc and gives the focus back to the button that
// opened it.

import { Box, Button, Drawer } from '@mui/material'
import FindingDetail from './FindingDetail.jsx'
import MetricDetail from './MetricDetail.jsx'
import ProfileDetail from './ProfileDetail.jsx'
import UseCaseDetail from './UseCaseDetail.jsx'

// A dimension can be named by its key ("working_memory") or by its name ("Working memory").
const matches = (item, key, name) => item && (item.key === key || item.name === key || (name && item.name === name))

function DetailContent({ detail, view, onGoToDimension }) {
  const { models, sample } = view
  const findSection = (key, name) => view.sections.find((section) => matches(section, key, name)) ?? null
  const findDimension = (key, name) => view.dimensions.find((dimension) => matches(dimension, key, name)) ?? null

  if (detail.kind === 'metric') {
    // Already in the Dimensions tab: no "Open in Dimensions" button.
    return <MetricDetail metric={detail.metric} section={detail.section} models={models} sample={sample} />
  }
  if (detail.kind === 'finding') {
    return (
      <FindingDetail
        finding={detail.finding}
        section={detail.finding.dimension ? findSection(detail.finding.dimension) : null}
        sample={sample}
        onGoToDimension={onGoToDimension}
      />
    )
  }
  if (detail.kind === 'profile') {
    const { item } = detail
    return (
      <ProfileDetail
        item={item}
        model={detail.model}
        kind={detail.strong ? 'strong' : 'weak'}
        dimension={findDimension(item.key, item.name)}
        section={findSection(item.key, item.name)}
        models={models}
        sample={sample}
        onGoToDimension={onGoToDimension}
      />
    )
  }
  if (detail.kind === 'useCase') {
    return (
      <UseCaseDetail
        context={detail.context}
        findDimension={findDimension}
        findSection={findSection}
        models={models}
        sample={sample}
        onGoToDimension={onGoToDimension}
      />
    )
  }
  return null
}

export default function DetailDrawer({ open, detail, view, onClose, onGoToDimension }) {
  return (
    <Drawer
      anchor="right"
      open={open}
      onClose={onClose}
      slotProps={{
        paper: {
          className: 'rx-paper',
          sx: { width: { xs: '100%', sm: 480, md: 'max(480px, 34vw)' }, maxWidth: '100%' },
          'aria-labelledby': 'results-detail-title',
        },
      }}
    >
      <Box className="rx-drawer" role="region" aria-label="Details">
        <div className="rx-topbar">
          <Button size="small" variant="text" color="inherit" onClick={onClose} aria-label="Close details">
            Close
          </Button>
        </div>
        {detail && <DetailContent detail={detail} view={view} onGoToDimension={onGoToDimension} />}
      </Box>
    </Drawer>
  )
}

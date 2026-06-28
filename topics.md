# arXiv weekly monitor — topic descriptions (semantic / SPECTER2)
#
# Format:  Topic name: a 1-2 sentence natural-language description.
#   - One topic per line; a line may wrap onto indented continuation lines, which
#     are appended to the description.
#   - Each description is embedded by SPECTER2 and used as a semantic ANCHOR.
#     Papers are scored by cosine similarity of their (title+abstract) embedding
#     to these anchors -- no keyword matching, so synonyms and paraphrases match
#     by MEANING (e.g. "stellar tidal disruption" ~ "tidal disruption event").
#   - Write descriptions the way you'd describe the topic to a colleague. Name the
#     physics, the methods, and (where it matters) what to EXCLUDE -- the model
#     uses negative phrasing too (e.g. "not generic cosmology").
#   - PRIORITY: prefix a topic name with '*' to prioritize it. Its top papers (up to
#     PRIORITY_K, above PRIORITY_FLOOR in fetch.py) are guaranteed a full summary each
#     week, even if the global top-N would otherwise edge them out.
#   - Lines starting with # are comments. Blank lines separate topics.
#
# Starter descriptions across X-ray / high-energy astrophysics and astrostatistics.
# Edit freely; prune topics you don't track.

# --- Spectral modelling & X-ray spectroscopy (core) ---
X-ray spectroscopy: High-resolution X-ray spectroscopy of cosmic sources, including
  microcalorimeter and grating spectra, emission- and absorption-line diagnostics,
  velocity and abundance measurements from X-ray spectra.

Spectral fitting: Methods, software, and statistics for fitting X-ray spectra and
  building spectral models (Xspec, SPEX, ISIS), including fit statistics, model
  parameter estimation, and forward-folding through instrument responses.

Atomic data & plasma codes: Atomic data and plasma emission or photoionization codes
  for modelling X-ray spectra (AtomDB/APEC, SPEX, Cloudy, charge exchange) — line
  emissivities, ionization balance, and calibration for high-resolution spectroscopy.

Machine learning in X-ray astronomy: Machine learning, neural networks, and emulators
  applied to X-ray and high-energy astrophysics — spectral emulation, classification,
  anomaly detection, and inference accelerated by learned models; not generic
  machine-learning-for-cosmology or galaxy-morphology work.

# --- Astrostatistics & inference ---
Astrostatistics (high-energy): Bayesian and statistical inference methodology applied to
  high-energy astrophysics — model selection, MCMC and nested sampling, Gaussian
  processes, and simulation-based inference for X-ray and gamma-ray spectra and timing.
  Not generic cosmology, large-scale-structure, or gravitational-wave statistics.

# --- Accretion & compact objects ---
Accretion physics: Physics of accretion onto compact objects — accretion disks, flows,
  winds and outflows, super-Eddington accretion, and disk-corona coupling around black
  holes and neutron stars.

X-ray reverberation: X-ray reverberation mapping and Fe-K / continuum time lags in
  accreting black holes — light-travel delays between the coronal continuum and reflected
  emission probing inner-disk geometry; lag-frequency and lag-energy spectra.

Relativistic reflection: Relativistic disk reflection and the broad iron-K line from the
  inner accretion disk around black holes and neutron stars; reflection modelling
  (relxill, reflionx), black-hole spin and coronal-geometry measurements.

X-ray corona: The hot X-ray-emitting corona of accreting black holes — Comptonization of
  disk photons, coronal geometry and temperature, and the hard X-ray continuum;
  warm-corona and soft-excess models.

Quasi-periodic oscillations: Quasi-periodic oscillations and broadband X-ray timing /
  variability in accreting black holes and neutron stars — QPO frequencies, power spectra,
  and their connection to accretion-flow dynamics.

X-ray polarimetry: X-ray polarimetry of high-energy sources, especially IXPE — polarization
  degree and angle of accreting compact objects, magnetars, and supernova remnants, and what
  polarization reveals about geometry and magnetic fields.

# --- Source classes ---
Active galactic nuclei: Active galactic nuclei and their X-ray emission — Seyferts, quasars,
  blazars, obscuration and the torus, ultra-fast outflows, and changing-look AGN.

Black hole binaries: Galactic black-hole X-ray binaries and microquasars — outbursts,
  spectral-state transitions, disk-corona evolution, and jet/accretion coupling.

Tidal disruption events: Tidal disruption of stars by massive black holes — X-ray and
  multiwavelength flares, accretion-disk formation, and late-time evolution.

Neutron stars: Accreting and isolated neutron stars — X-ray bursts, thermonuclear bursts,
  thermal emission, equation of state, and NICER-style pulse-profile constraints.

Pulsars & magnetars: Pulsars and magnetars in X-rays and gamma-rays — accreting X-ray
  pulsars, rotation-powered pulsars, magnetar bursts and persistent emission, cyclotron lines.

Ultraluminous X-ray sources: Ultraluminous X-ray sources — super-Eddington accreting
  compact objects, pulsating ULXs, and ULX spectral and timing properties.

Gamma-ray bursts: Gamma-ray bursts and their afterglows — prompt emission, X-ray afterglows,
  central-engine and progenitor constraints, and high-energy transients such as those found
  by Einstein Probe.

# --- Diffuse & extended ---
Supernova remnants: Supernova remnants in X-rays — shock-heated thermal plasma, nonthermal
  synchrotron emission, abundance and ionization-state mapping, and remnant dynamics.

*Galaxy clusters (X-ray): X-ray studies of galaxy clusters and the intracluster medium —
  cool cores, cooling flows, metal enrichment, turbulence and bulk motions, and cluster
  outskirts; high-resolution XRISM/Resolve cluster spectroscopy.

Hot gas / CGM: Hot X-ray-emitting gas in and around galaxies — the circumgalactic medium,
  galactic hot halos and outflows, and diffuse soft X-ray emission.

# --- Missions & instruments ---
X-ray missions: Instrument, calibration, and mission papers for X-ray observatories —
  XRISM/Resolve, Athena/X-IFU, Chandra, XMM-Newton, NuSTAR, eROSITA, NICER, IXPE, and
  Einstein Probe — including instrument performance and survey/catalogue releases.

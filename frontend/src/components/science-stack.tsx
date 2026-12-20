"use client";

import * as React from "react";
import { ShieldCheck } from "lucide-react";

/**
 * Monochrome wordmark strip for the scientific Python ecosystem LensLab is
 * built on. Text-only on purpose: real third-party logos would clash with the
 * app's neutral palette and read as decoration rather than provenance.
 */
const GROUPS: Array<{ label: string; items: string[] }> = [
  { label: "Chemistry", items: ["SpectroChemPy", "RamPy", "spectrapepper", "pybaselines", "nmrglue", "Radis", "RDKit", "Open Babel", "ChemPy", "Cantera"] },
  { label: "Life science", items: ["Biopython", "SciPy", "statsmodels", "PyMC"] },
  { label: "Space & beam", items: ["Astropy", "SunPy", "ObsPy", "scikit-beam", "Pint"] },
  { label: "Materials", items: ["pymatgen", "ASE", "pyiron"] },
  { label: "Data & pipelines", items: ["yadg", "obsarray", "CoMet Toolkit", "punpy", "datalab", "Sensor Management System", "time.IO", "Snakemake", "Dask", "Prefect"] },
  { label: "Tracking", items: ["SAM 2", "Norfair", "ByteTrack", "OC-SORT", "Roboflow Trackers", "OpenCV"] },
];

const ALL = GROUPS.flatMap((group) => group.items);

function Strip({ ariaHidden }: { ariaHidden?: boolean }) {
  return (
    <div className="flex shrink-0 items-center" aria-hidden={ariaHidden}>
      {ALL.map((name) => (
        <span key={name} className="flex shrink-0 items-center">
          <span className="whitespace-nowrap px-3 text-[11.5px] font-medium tracking-[-0.01em] text-white/40 transition-colors duration-300 hover:text-white/80">
            {name}
          </span>
          <span className="size-[3px] shrink-0 rounded-full bg-white/12" />
        </span>
      ))}
    </div>
  );
}

export function ScienceStack({ className }: { className?: string }) {
  return (
    <div className={className}>
      <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1.5 text-[10px] uppercase tracking-[0.16em] text-white/25">
        <span className="inline-flex items-center gap-1.5">
          <ShieldCheck className="size-3 text-white/40" />
          Grounded in open science
        </span>
        <span className="hidden h-3 w-px bg-white/10 sm:block" />
        <span className="normal-case tracking-normal text-white/30">
          Every number is computed locally — never invented by a model
        </span>
      </div>

      <div className="marquee-shell edge-fade mt-3 overflow-hidden">
        <div className="marquee-track flex w-max">
          <Strip />
          <Strip ariaHidden />
        </div>
      </div>
    </div>
  );
}

export default ScienceStack;

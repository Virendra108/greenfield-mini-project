"""Runs the full synthesis pipeline and writes the CSV files."""

import time
from pathlib import Path

import pandas as pd

from greenfield.synthesis.activity_builder import ActivityBuilder
from greenfield.synthesis.base_loader import BaseDatasetLoader
from greenfield.synthesis.config import SynthesisConfig
from greenfield.synthesis.history_builder import HistoryBuilder
from greenfield.synthesis.noise_injector import NoiseInjector
from greenfield.synthesis.volume_scaler import VolumeScaler
from greenfield.utils.logger import get_logger

log = get_logger(__name__)


class DataSynthesizer:
    """Glues the individual builders together in the right order.

    Typical use:
        synth = DataSynthesizer()
        datasets = synth.run()
        synth.save(datasets)
    """

    def __init__(self, config: SynthesisConfig | None = None):
        self._cfg = config or SynthesisConfig()
        # clean copy of employees, before noise; handy for tests and checks
        self.clean_employees: pd.DataFrame | None = None

    @property
    def config(self) -> SynthesisConfig:
        return self._cfg

    def run(self) -> dict[str, pd.DataFrame]:
        started = time.perf_counter()

        base = BaseDatasetLoader(self._cfg.raw_csv).load()
        employees = VolumeScaler(base, self._cfg).scale()
        history = HistoryBuilder(employees, base, self._cfg).build()

        activity = ActivityBuilder(employees, self._cfg)
        projects = activity.build_projects()
        assignments = activity.build_assignments(projects)
        reviews = activity.build_reviews(assignments)

        self.clean_employees = employees
        messy_employees = NoiseInjector(self._cfg.noise_share, self._cfg.seed).apply(employees)

        log.info("Synthesis finished in %.1fs", time.perf_counter() - started)
        # keys become the CSV file names
        return {
            "employees": messy_employees,
            "employee_history": history,
            "projects": projects,
            "project_assignments": assignments,
            "performance_reviews": reviews,
        }

    def save(self, datasets: dict[str, pd.DataFrame], output_dir: Path | None = None) -> list[Path]:
        out = Path(output_dir or self._cfg.output_dir)
        out.mkdir(parents=True, exist_ok=True)

        written = []
        for name, df in datasets.items():
            path = out / f"{name}.csv"
            # plain YYYY-MM-DD so MySQL can load the dates without conversion
            df.to_csv(path, index=False, date_format="%Y-%m-%d")
            written.append(path)
            log.info("Wrote %-22s %9s rows", path.name, f"{len(df):,}")
        return written

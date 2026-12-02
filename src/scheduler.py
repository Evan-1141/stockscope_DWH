"""
StockScope Scheduler Module
Configurable job scheduling for automated data capture.
"""

import logging
import threading
from datetime import datetime
from typing import Optional, List, Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.events import EVENT_JOB_EXECUTED, EVENT_JOB_ERROR

from src.config import CAPTURE_INTERVAL_SECONDS, setup_logging, get_emiten_list
from src.utils import now_local
from src.etl import run_batch_capture

logger = setup_logging("stockscope.scheduler")


class CaptureScheduler:
    """
    Manages scheduled capture jobs.
    
    Key principles:
    - User must explicitly start the scheduler
    - Provides start/stop control
    - Prevents overlapping jobs
    - Configurable interval
    """
    
    def __init__(self):
        self._scheduler: Optional[BackgroundScheduler] = None
        self._is_running = False
        self._lock = threading.Lock()
        self._job_running = False
        self._last_run: Optional[datetime] = None
        self._run_count = 0
        self._error_count = 0
    
    @property
    def is_running(self) -> bool:
        return self._is_running
    
    @property
    def last_run(self) -> Optional[datetime]:
        return self._last_run
    
    @property
    def stats(self) -> dict:
        next_run = None
        if self._scheduler and self._is_running:
            try:
                job = self._scheduler.get_job("stockscope_capture")
                if job and hasattr(job, "next_run_time"):
                    next_run = job.next_run_time
            except Exception:
                pass

        if not self._is_running:
            state_label = "STOPPED"
            state_desc = "Scheduler daemon is stopped"
        elif self._run_count == 0:
            state_label = "WAITING"
            state_desc = "Daemon active — awaiting first scheduled cycle"
        else:
            state_label = "RUNNING"
            state_desc = f"Daemon active — {self._run_count} cycle(s) executed"

        return {
            "is_running": self._is_running,
            "state_label": state_label,
            "state_desc": state_desc,
            "last_run": self._last_run,
            "next_run": next_run,
            "run_count": self._run_count,
            "error_count": self._error_count,
        }
    
    def start(
        self,
        interval_seconds: Optional[int] = None,
        emiten_list: Optional[List[str]] = None,
        data_types: Optional[List[str]] = None,
        preprocessing_strategy: Optional[str] = None,
    ):
        """
        Start the scheduler.
        
        Args:
            interval_seconds: Capture interval in seconds (from config if None)
            emiten_list: List of stock codes to capture
            data_types: Data types to capture
            preprocessing_strategy: Preprocessing strategy name
        """
        if self._is_running:
            logger.warning("Scheduler is already running")
            return
        
        interval = interval_seconds or CAPTURE_INTERVAL_SECONDS
        emitens = emiten_list or get_emiten_list()
        types = data_types or ["orderbook", "broker_summary"]
        
        self._scheduler = BackgroundScheduler()
        
        def capture_job():
            """The actual scheduled job."""
            with self._lock:
                if self._job_running:
                    logger.warning("Previous capture job still running, skipping")
                    return
                self._job_running = True
            
            try:
                logger.info(f"Scheduled capture started: {emitens}")
                result = run_batch_capture(
                    emiten_list=emitens,
                    data_types=types,
                    preprocessing_strategy=preprocessing_strategy,
                    skip_gui_navigation=True,
                )
                self._last_run = now_local()
                self._run_count += 1
                
                if result["status"] != "completed":
                    self._error_count += 1
                    logger.warning(f"Scheduled capture had failures: {result.get('failed', 0)} failed")
                
            except Exception as e:
                self._error_count += 1
                logger.error(f"Scheduled capture error: {e}")
            finally:
                with self._lock:
                    self._job_running = False
        
        self._scheduler.add_job(
            capture_job,
            trigger="interval",
            seconds=interval,
            id="stockscope_capture",
            replace_existing=True,
            max_instances=1,
        )
        
        def on_error(event):
            if event.exception:
                logger.error(f"Scheduler job error: {event.exception}")
                self._error_count += 1
        
        self._scheduler.add_listener(on_error, EVENT_JOB_ERROR)
        
        self._scheduler.start()
        self._is_running = True
        
        logger.info(
            f"Scheduler started: interval={interval}s, "
            f"emitens={emitens}, types={types}"
        )
    
    def stop(self):
        """Stop the scheduler."""
        if not self._is_running:
            logger.warning("Scheduler is not running")
            return
        
        if self._scheduler:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None
        
        self._is_running = False
        logger.info("Scheduler stopped")
    
    def run_once(
        self,
        emiten_list: Optional[List[str]] = None,
        data_types: Optional[List[str]] = None,
        preprocessing_strategy: Optional[str] = None,
    ) -> dict:
        """
        Run a single capture immediately (no scheduling).
        Useful for testing and debugging.
        """
        emitens = emiten_list or get_emiten_list()
        types = data_types or ["orderbook", "broker_summary"]
        
        logger.info(f"Running single capture: {emitens}")
        
        result = run_batch_capture(
            emiten_list=emitens,
            data_types=types,
            preprocessing_strategy=preprocessing_strategy,
            skip_gui_navigation=True,
        )
        
        self._last_run = now_local()
        self._run_count += 1
        
        return result


# Global scheduler instance
scheduler = CaptureScheduler()

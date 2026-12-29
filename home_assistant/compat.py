"""Find the pipeline stage class in Home Assistant before and after version 2026.12."""
def stage_class():
    try:
        from homeassistant.components.assist_pipeline import default_pipeline as dp
        return dp._DefaultPipelineProcessor
    except (ImportError, AttributeError):
        from homeassistant.components.assist_pipeline.pipeline import PipelineRun
        return PipelineRun


def run_of(obj):
    return getattr(obj, "host", obj)

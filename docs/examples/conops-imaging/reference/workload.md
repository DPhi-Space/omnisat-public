# CONOPS imaging workload manifest

Generated from `docs/examples/conops-imaging/workload.yaml`. Do not edit directly.

[Full-pipeline imaging CONOPS](../README.md)

```yaml
# Full-pipeline imaging job. Follow README.md in this directory before submitting it.
# Replace tenant-a in the image with your Tenant ID.
#
# The job asks orbit-service when each catalog target next passes, then asks camera-service
# for a capture of the soonest one, so it can start at any time. It then waits for the product, segments and
# analyses it, and saves the results in tenant storage.
spec:
  components:
    - name: conops-driver
      mode: job
      image: registry.dphi.space/tenant-a/conops/imaging:v3
      gpuRequest: true
      memory: "8"
      command: ["python", "/app/conops_imaging.py"]
      env:
        # The job adds its unique runtime name to this prefix for its files and requests.
        - name: IMAGE_NAME
          value: conops_capture
        # Accept a capture window up to two mission-hours ahead, the most camera-service
        # searches.
        - name: ACCESS_HORIZON_SECONDS
          value: "7200"
        # One-second exposure tested with the Stable Thor simulated camera.
        - name: MIN_WINDOW_SECONDS
          value: "1"
        # Phase 6 sends the captured image and the target name to this vision model.
        # If LLM inference is unavailable, the job writes a placeholder report and continues.
        - name: VLLM_MODEL
          value: qwen2.5-vl-3b-instruct
        # Set both coordinates to use one target instead of the built-in catalog.
        # - name: TARGET_LAT
        #   value: "45.4408"
        # - name: TARGET_LON
        #   value: "12.3155"
        # Image-line duration (seconds). Reserved pointing window is longer (~+2 s margin).
        - name: MIN_WINDOW_SECONDS
          value: "5"
```

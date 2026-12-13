# Related Work: Opportunistic Compute, Availability Prediction, and Workload Scheduling

This document surveys the foundational literature and prior work informing the design, empirical evaluation, and scheduling architecture of **IdleGrid**. It serves as the literature review and related-work foundation for the conference paper.

---

## 1. Cycle-Stealing and Desktop Grid Computing

Opportunistic computing—harvesting unutilized CPU cycles from idle workstations—has a long history in distributed systems.

### 1.1 HTCondor (formerly Condor)
* **Foundational Work:** Litzkow, Livny, and Mutka (1988) [1]; Thain, Tannenbaum, and Livny (2005) [2].
* **Mechanism:** HTCondor monitors user activity (keyboard strokes, mouse events, CPU load) on networked workstations. When an owner is absent, HTCondor places batch jobs on the node. Upon owner return, the guest job is suspended or evicted.
* **Preemption & Checkpointing:** To avoid losing compute progress during evictions, HTCondor introduced user-level checkpointing (`condor_compile`), serializing process memory and open file descriptors into disk checkpoints.
* **Limitations in Student Laptop Fleets:**
  1. *Heavyweight Checkpointing Overhead:* Modern machine learning workloads rely on dynamic C/C++ extensions, multi-threading runtimes (OpenMP, MKL), and SIMD/accelerator states that cannot be cleanly checkpointed via user-space memory dumps without specialized container runtimes.
  2. *Reactive Eviction Policy:* HTCondor makes placement decisions without predicting *how long* the harvestable window will persist. On personal student laptops with high arrival stochasticity, reactive assignment leads to repeated interruptions and thrashing.

### 1.2 BOINC and Volunteer Computing
* **Foundational Work:** Anderson (2004, 2020) [3, 4] (e.g., *SETI@home*).
* **Mechanism:** BOINC coordinates volunteer nodes globally across heterogeneous networks. Work units are pulled by worker daemons and processed when screensavers activate or user inactivity passes a threshold.
* **Limitations in Team Laptop Fleets:**
  1. *Coarse Granularity and Latency:* BOINC is engineered for embarrassingly parallel, throughput-oriented tasks with deadlines spanning days. It lacks the low-latency coordination required for interactive hyperparameter optimization (HPO) studies.
  2. *Absence of Multi-Resource Guarantees:* Volunteer compute clients typically do not coordinate peer-to-peer or balance migration timers based on calibrated remaining-duration quantiles.

---

## 2. Host Availability and Inactivity Modeling

Predicting the availability of non-dedicated compute nodes has been studied extensively using empirical trace repositories.

### 2.1 Empirical Trace Characterization
* **Trace Archives:** The Failure Trace Archive (FTA) (Kondo et al., 2010) [5] and enterprise desktop grid traces (Kondo et al., 2004; Nurmi et al., 2005) [6, 7].
* **Observed Distributions:** Workstation idle times exhibit heavy-tailed properties, frequently modeled by hyperexponential, Weibull, or lognormal distributions rather than memoryless Poisson processes (Nurmi et al., 2005) [7].
* **Lindy's Law / Aging Effect:** In heavy-tailed distributions, expected remaining idle time often increases with the time already spent idle:
  $$\mathbb{E}[T_{\text{remaining}} \mid T_{\text{elapsed}} = \tau] \propto \tau$$
  While effective for long-running institutional desktop clusters, student laptop fleets introduce non-stationary boundaries (e.g., classes ending on the hour, commuting/sleep gaps, battery unplugging) that violate stationary power-law assumptions.

### 2.2 Statistical and Machine Learning Predictors
* **Autoregressive and Pattern-Based Predictors:** Wolski et al. (1999) [8] developed network weather service forecasting for volatile grid resources, while Ren et al. (2007) [9] evaluated semi-Markov and pattern-based prediction of resource availability in fine-grained cycle sharing systems.
* **IdleGrid's Advance:** Prior predictors predominantly focused on predicting *mean* availability, binary availability probabilities $P(\text{available} \ge \Delta t)$, or point estimates. IdleGrid uses multi-quantile gradient boosting regression ($q_{10}, q_{20}, q_{50}$) directly on log-scale remaining duration:
  $$\mathcal{L}_{\alpha}(y, \hat{y}) = \max(\alpha (y - \hat{y}), (1 - \alpha)(\hat{y} - y))$$
  Provided the quantile model is well-calibrated on the target fleet, the 20th percentile ($q_{20}$) serves as a risk-calibrated lower bound: placing a job of estimated duration $t$ on a laptop where $\hat{q}_{20} \ge t$ targets an empirical $\sim 80\%$ uninterrupted completion rate without assuming homoscedastic errors.

---

## 3. Closest Prior Work and How We Differ

Several studies directly investigate predicting host availability to guide opportunistic job scheduling:

* **ML-Based Idle-Time Prediction in Volunteer Computing:** McGough et al. (2018) [10] apply machine learning models (Random Forests and Multilayer Perceptrons) to predict idle durations in volunteer computing environments and route jobs to machines with the longest predicted idle windows, demonstrating substantial energy savings in trace-driven simulation.
* **Multi-State Availability Prediction and Replication:** Rood and Lewis (2008, 2009, 2010) [11, 12, 13] model multi-state resource availability (distinguishing user-active, CPU-busy, and eviction states) and use online availability predictions to guide job scheduling and task replication on computational grids.
* **Scheduling Under Uncertain Availability Predictions:** Canon, Essafi, and Trystram (2014) [14] study proactive scheduling on desktop grids when availability interval predictions carry uncertainty, proving execution-time bounds by selecting sufficiently large intervals and incorporating structural slack time.

### How IdleGrid Differs
1. **Modern Personal Laptops Across Three OSes:** Unlike institutional lab desktops in legacy desktop grids, student laptops regularly sleep (lid-close gaps), run on battery vs. AC power, and span Windows, macOS, and Ubuntu/Linux with heterogeneous input-detection APIs.
2. **Fine-Grained 15-Second Multi-Signal Dataset:** IdleGrid records 15-second telemetry combining exact user inactivity (`user_inactivity_sec`), host CPU excluding guest jobs, RAM pressure, and AC/battery status without capturing privacy-sensitive keystrokes or screen contents.
3. **Calibrated Quantile Bounds:** Rather than point estimates or fixed heuristics, IdleGrid predicts explicit quantiles ($q_{10}, q_{20}, q_{50}$) and pairs them with a sub-second local kill switch and lazy migration.
4. **Live Closed-Loop Evaluation:** Beyond offline trace-driven simulation, IdleGrid evaluates predictive scheduling end-to-end on a live team laptop fleet running real distributed ML workloads.

---

## 4. Transient Cloud Compute (Spot / Preemptible Instances)

Cloud providers expose surplus datacenter capacity at steep discounts (e.g., AWS EC2 Spot Instances) with the caveat of unilateral preemption.

### 4.1 Preemption Warning Mechanisms
* **Cloud Preemption Notices:** Cloud spot platforms typically issue provider warnings (such as a 2-minute notice on AWS EC2 Spot) before reclaiming capacity.
* **IdleGrid Contrast:** On personal student laptops, even a multi-second preemption delay is unacceptable. An owner opening their laptop lid expects immediate UI responsiveness. IdleGrid implements a **sub-second local OS kill switch** (< 1 s pause latency, polling input at 250 ms intervals) that freezes running compute before the Dispatcher coordinator is alerted.

### 4.2 Spot Placement and Interruption Prediction
* **Placement and Checkpointing Strategies:** Sharma et al. (2015) [15] and Subramanya et al. (2015) [16] model interruption rates and design fault-tolerant placement/migration policies (e.g., *SpotCheck*, *SpotOn*) to run workloads reliably on volatile spot instances.
* **Differences in IdleGrid Domain:** Cloud spot preemption is driven by datacenter capacity markets, whereas laptop availability is governed by human schedules, power states, and academic routines.

---

## 5. Workload Scheduling for Distributed Hyperparameter Optimization (HPO)

* **Optuna:** Akiba et al. (2019) [17] introduced define-by-run hyperparameter search using Tree-structured Parzen Estimators (TPE) and asynchronous ask-and-tell orchestration.
* **Fault-Tolerance Synergy:** Unlike monolithic multi-day model pre-training, distributed HPO comprises many discrete, moderate-length trials (e.g., 2–20 minutes). If a laptop owner returns and stays active past the migration threshold (default 5 minutes), the interrupted trial is cleanly restarted on another idle laptop without requiring heavyweight process-memory checkpointing.

---

## 6. Comparative Positioning Matrix

| Dimension | HTCondor | BOINC | Cloud Spot Schedulers | IdleGrid |
| :--- | :--- | :--- | :--- | :--- |
| **Node Target** | Institutional desktops / clusters | Volunteer PCs | Enterprise datacenters | Student laptops (Win/macOS/Linux) |
| **Preemption Model** | Reactive eviction | Reactive / Coarse deadlines | Provider termination notice | **Sub-second local OS kill switch** |
| **Availability Modeling** | Threshold rules | Static host benchmarks | Market volatility models | **Calibrated quantile ML ($q_{10}, q_{20}, q_{50}$)** |
| **Fault Recovery** | Memory dumps / migration | Work-unit reassignment | Cloud re-provisioning / VM migration | **Instant local pause + lazy trial migration** |
| **Workload Optimization** | Generic batch jobs | Embarrassingly parallel tasks | Long-running cloud workloads | **Distributed Optuna HPO + Python ML scripts** |
| **Privacy Safeguards** | Root/daemon monitoring | Sandboxed client | Hypervisor isolation | **Zero keystroke/screen capture; inactivity scalar only** |

---

## 7. References

1. Litzkow, M. J., Livny, M., & Mutka, M. W. (1988). Condor—a hunter of idle workstations. *Proceedings of the 8th International Conference on Distributed Computing Systems (ICDCS)*, 104–111.
2. Thain, D., Tannenbaum, T., & Livny, M. (2005). Distributed computing in practice: The Condor experience. *Concurrency and Computation: Practice and Experience*, 17(2–4), 323–356.
3. Anderson, D. P. (2004). BOINC: A system for public-resource computing and storage. *Fifth IEEE/ACM International Workshop on Grid Computing (GRID)*, 4–10.
4. Anderson, D. P. (2020). BOINC: A platform for volunteer computing. *Journal of Grid Computing*, 18(1), 99–122.
5. Kondo, D., Javadi, B., Iosup, A., & Epema, D. H. J. (2010). The Failure Trace Archive: Enabling comparative analysis of failures in diverse distributed systems. *10th IEEE/ACM International Conference on Cluster, Cloud and Grid Computing (CCGrid)*, 398–407.
6. Kondo, D., Chien, A. A., & Casanova, H. (2004). Resource management for rapid application turnaround on enterprise desktop grids. *Proceedings of the ACM/IEEE SC 2004 Conference (SC '04)*. https://doi.org/10.1109/SC.2004.53
7. Nurmi, D., Brevik, J., & Wolski, R. (2005). Modeling machine availability in enterprise and wide-area distributed computing environments. *Euro-Par 2005: Parallel Processing*, 432–441.
8. Wolski, R., Spring, N. T., & Hayes, J. (1999). The network weather service: A distributed resource performance forecasting service for metacomputing. *Future Generation Computer Systems*, 15(5–6), 757–768.
9. Ren, X., Lee, S., Eigenmann, R., & Bagchi, S. (2007). Prediction of resource availability in fine-grained cycle sharing systems and empirical evaluation. *Journal of Grid Computing*, 5(2), 173–195.
10. McGough, A. S., Forshaw, M., Brennan, J., Al Moubayed, N., & Bonner, S. (2018). Using machine learning to reduce the energy wasted in volunteer computing environments. *2018 Ninth International Green and Sustainable Computing Conference (IGSC)*, 1–8. (Preprint: arXiv:1810.08675)
11. Rood, B., & Lewis, M. J. (2008). Scheduling on the grid via multi-state resource availability prediction. *9th IEEE/ACM International Conference on Grid Computing (GRID)*, 126–135.
12. Rood, B., & Lewis, M. J. (2009). Grid resource availability prediction-based scheduling and task replication. *Journal of Grid Computing*, 7(4), 479–500.
13. Rood, B., & Lewis, M. J. (2010). Availability prediction based replication strategies for grid environments. *10th IEEE/ACM International Conference on Cluster, Cloud and Grid Computing (CCGrid)*, 25–33.
14. Canon, L.-C., Essafi, A., & Trystram, D. (2014). A proactive approach for coping with uncertain resource availabilities on desktop grids. *Proceedings of the 21st International Conference on High Performance Computing (HiPC)*, 1–9.
15. Sharma, P., Lee, S., Guo, T., Irwin, D., & Shenoy, P. J. (2015). SpotCheck: Designing a derivative IaaS cloud on the spot market. *Proceedings of the Tenth European Conference on Computer Systems (EuroSys '15)*, 16:1–16:15.
16. Subramanya, S., Guo, T., Sharma, P., Irwin, D., & Shenoy, P. J. (2015). SpotOn: A batch computing service for the spot market. *Proceedings of the Sixth ACM Symposium on Cloud Computing (SoCC '15)*, 329–341.
17. Akiba, T., Sano, S., Yanase, T., Ohta, T., & Koyama, M. (2019). Optuna: A next-generation hyperparameter optimization framework. *Proceedings of the 25th ACM SIGKDD International Conference on Knowledge Discovery & Data Mining (KDD)*, 2623–2631.

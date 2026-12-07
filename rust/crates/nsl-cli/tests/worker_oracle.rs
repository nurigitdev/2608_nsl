mod support;
use nsl_cli::*;
use nsl_core::*;
use nsl_integration::*;
use nsl_runtime::*;
use std::sync::atomic::{AtomicUsize, Ordering};
use support::*;
mod worker_support;
use worker_support::*;
struct Wrong<'a>(&'a VerifiedPackageSkillResolver);
impl SkillResolver for Wrong<'_> {
    fn resolve(&self, _: &str, _: &str) -> Result<ResolvedSkill, SkillResolutionError> {
        self.0.resolve("ACTUAL", "1.0.0")
    }
}
struct Runtime<'a, 'b> {
    engine: &'a RuntimeEngine<'b>,
    mode: &'a str,
    calls: AtomicUsize,
}
impl WorkerRuntimePort for Runtime<'_, '_> {
    fn execute<'a>(
        &'a self,
        s: &'a ResolvedSkill,
        j: &'a SkillExecutionJob,
    ) -> WorkerRuntimeFuture<'a> {
        Box::pin(async move {
            self.calls.fetch_add(1, Ordering::SeqCst);
            let mut r = WorkerRuntimePort::execute(self.engine, s, j).await?;
            match self.mode {
                "result-execution" => r.execution_id = "FOREIGN".into(),
                "result-skill" => r.skill_id = "FOREIGN".into(),
                "result-version" => r.skill_version = "FOREIGN".into(),
                "result-hash" => r.semantic_hash = format!("sha256:{}", "2".repeat(64)),
                "secret-result" => {
                    r.error = Some(RuntimeErrorInfo {
                        code: "NSL-E8001".into(),
                        category: "RUNTIME".into(),
                        message: "Bearer SYNTHETIC_TEST_ONLY".into(),
                        node_id: None,
                        detail_code: None,
                    })
                }
                _ => {}
            }
            if let Some(status) = self.mode.strip_prefix("status-") {
                r.status = status.parse().unwrap();
                r.error = None;
            }
            Ok(r)
        })
    }
}
struct Sink {
    inner: InMemoryProgressSink,
    fail: usize,
    attempts: AtomicUsize,
}
impl ProgressSink for Sink {
    fn publish<'a>(&'a self, c: &'a ProgressContext, e: &'a ProgressEvent) -> ProgressFuture<'a> {
        Box::pin(async move {
            let attempt = self.attempts.fetch_add(1, Ordering::SeqCst) + 1;
            if attempt == self.fail {
                return Err(ProgressSinkError::Unavailable);
            }
            self.inner.publish(c, e).await
        })
    }
}
fn run<F: std::future::Future>(f: F) -> F::Output {
    tokio::runtime::Builder::new_current_thread()
        .enable_time()
        .build()
        .unwrap()
        .block_on(f)
}

#[test]
fn actual_native_worker_result_progress_bytes_and_call_counts_match_original_or_approved_rejection()
{
    let mut count = 0;
    for row in worker_support::rows()
        .into_iter()
        .filter(|r| text(at(r, "kind")) == "worker")
    {
        let mode = text(at(&row, "mode"));
        let c = catalog();
        let resolver = VerifiedPackageSkillResolver::new(&[package(&row)]).unwrap();
        let wrong = Wrong(&resolver);
        let tools = MockToolExecutor::new(
            c.clone(),
            std::collections::BTreeMap::from([(
                "TEST.READ".into(),
                std::sync::Arc::new(|_: &std::collections::BTreeMap<String, Value>| {
                    Ok(MockToolResult::from(Value::Int(7.into())))
                }) as FixtureHandler,
            )]),
            8_388_608,
        );
        let auth = StaticReadAuthorizer::default();
        let m = InMemoryToolMeasurementSink::default();
        let engine = RuntimeEngine::new(
            &c,
            &tools,
            &auth,
            &m,
            RuntimeOptions {
                nso_limits: limits().nso,
                max_decimal_bytes: 8_388_608,
                environment: RuntimeEnvironment::Development,
            },
        );
        let rt = Runtime {
            engine: &engine,
            mode,
            calls: AtomicUsize::new(0),
        };
        let s = Sink {
            inner: sink(),
            fail: mode
                .strip_prefix("progress-")
                .map(|s| s.parse().unwrap())
                .unwrap_or(0),
            attempts: AtomicUsize::new(0),
        };
        let job = SkillExecutionJob::from_bytes(&unhex(text(at(&row, "job_hex"))), runner_limits())
            .unwrap();
        if mode == "normal" {
            assert!(matches!(
                SkillExecutionWorker::new(
                    &engine,
                    &resolver,
                    &s,
                    WorkerEvidencePolicy::SnapshotRequired,
                    runner_limits()
                ),
                Err(WorkerError::Boundary(WorkerBoundaryCode::InvalidDependency))
            ));
            assert_eq!(s.attempts.load(Ordering::SeqCst), 0);
        }
        let w = SkillExecutionWorker::new(
            &rt,
            if matches!(mode, "wrong-id" | "wrong-version") {
                &wrong
            } else {
                &resolver
            },
            &s,
            WorkerEvidencePolicy::Optional,
            runner_limits(),
        )
        .unwrap();
        let result = run(w.execute(&job));
        let path = at(&row, "rust_path");
        let inherited = *at(&row, "rust_runtime_error") == ValueData::Bool(true);
        if *path != ValueData::Null {
            let e = result.unwrap_err();
            assert!(matches!(&e, WorkerError::Type(_)));
            assert_eq!(e.code(), None);
            assert_eq!(e.path(), text(path));
            assert!(!format!("{e:?} {e}").contains("SYNTHETIC"));
        } else if inherited {
            let e = result.unwrap_err();
            assert!(matches!(e, WorkerError::Runtime(_)));
            assert_eq!(e.code(), None);
            assert_eq!(e.path(), "$.runtime");
            assert!(!format!("{e:?} {e}").contains("bad"));
        } else if *at(&row, "expected_error") != ValueData::Null {
            let e = result.unwrap_err();
            assert_eq!(e.path(), "$.worker");
            assert_eq!(e.code(), Some(text(at(&row, "expected_error"))));
        } else {
            assert_eq!(
                result.unwrap().to_bytes(),
                unhex(text(at(&row, "expected_result_hex"))),
                "{}",
                text(at(&row, "name"))
            );
        }
        let mut expected = match at(&row, "expected_progress") {
            ValueData::Array(a) => a.clone(),
            _ => panic!(),
        };
        let skill_reject = mode.starts_with("wrong-");
        let reject = (*path != ValueData::Null) || inherited;
        if reject {
            expected.truncate(if skill_reject { 1 } else { 3 });
        }
        let actual = s.inner.events("tenant-a").unwrap();
        for (e, data) in actual.iter().zip(&expected) {
            assert_eq!(e.to_bytes(), canonical_json(data).unwrap());
        }
        assert_eq!(
            actual
                .iter()
                .map(ProgressEvent::to_data)
                .collect::<Vec<_>>(),
            expected,
            "{}",
            text(at(&row, "name"))
        );
        let calls = if skill_reject || inherited {
            0
        } else {
            num(at(&row, "mock_calls"))
        };
        assert_eq!(tools.call_count().as_str().parse::<usize>().unwrap(), calls);
        assert_eq!(
            rt.calls.load(Ordering::SeqCst),
            if skill_reject {
                0
            } else {
                num(at(&row, "runtime_calls"))
            }
        );
        assert_eq!(
            s.attempts.load(Ordering::SeqCst),
            if reject {
                if skill_reject { 1 } else { 3 }
            } else {
                num(at(&row, "publish_attempts"))
            }
        );
        assert_eq!(num(at(&row, "live_write_calls")), 0);
        count += 1;
    }
    assert_eq!(count, 58);
}
#[test]
fn progress_sink_original_sequence_rules_and_approved_identity_denial_match() {
    let mut count = 0;
    for row in worker_support::rows()
        .into_iter()
        .filter(|r| text(at(r, "kind")) == "sink")
    {
        let s = sink();
        let ValueData::Array(events) = at(&row, "events") else {
            panic!()
        };
        let ValueData::Array(accepted) = at(&row, "accepted") else {
            panic!()
        };
        let mut expected = Vec::new();
        for (i, data) in events.iter().enumerate() {
            let e = ProgressEvent::from_data(data, runner_limits()).unwrap();
            let c = ProgressContext::new(
                "tenant-a".into(),
                e.spec().execution_id.clone(),
                e.spec().skill_id.clone(),
                e.spec().skill_version.clone(),
            )
            .unwrap();
            let result = run(s.publish(&c, &e));
            let drift = *at(&row, "approved_difference") != ValueData::Null && i == 1;
            if drift {
                let error = result.unwrap_err();
                assert!(error.is_identity());
                assert_eq!(error.code(), None);
            } else {
                assert_eq!(result.is_ok(), accepted[i] == ValueData::Bool(true));
                if result.is_ok() {
                    expected.push(data.clone());
                }
            }
        }
        assert_eq!(
            s.events("tenant-a")
                .unwrap()
                .iter()
                .map(ProgressEvent::to_data)
                .collect::<Vec<_>>(),
            expected
        );
        count += 1;
    }
    assert_eq!(count, 11);
}

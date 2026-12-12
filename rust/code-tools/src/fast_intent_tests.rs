use super::*;
use crate::syntax::reuse_tests::trace;
use std::cell::Cell;

// The original lexical rules are an independent oracle for events and full pages.
thread_local! {
    pub(super) static REFERENCE: Cell<bool> = const { Cell::new(false) };
}

pub(super) fn features(text: &str, mut emit: impl FnMut(&str, u8)) -> usize {
    fn variants(full: &str, emit: &mut impl FnMut(&str, u8)) {
        if full.is_ascii() && full.len() >= 5 {
            for suffix in ["ing", "ed", "es", "s"] {
                if let Some(base) = full.strip_suffix(suffix).filter(|s| s.len() >= 3) {
                    emit(base, 2);
                }
            }
            if let Some(base) = full.strip_suffix('e').filter(|s| s.len() >= 3) {
                emit(base, 2);
            }
        }
    }
    fn word(chars: &[char], emit: &mut impl FnMut(&str, u8)) {
        let full: String = chars.iter().flat_map(|c| c.to_lowercase()).collect();
        emit(&full, 0);
        let mut first = 0;
        for i in 1..chars.len() {
            let a = chars[i - 1];
            let b = chars[i];
            let next = chars.get(i + 1);
            if (a.is_lowercase() && b.is_uppercase())
                || (a.is_uppercase()
                    && b.is_uppercase()
                    && next.map(|c| c.is_lowercase()).unwrap_or(false))
                || a.is_ascii_digit() != b.is_ascii_digit()
            {
                if first < i {
                    let piece: String = chars[first..i]
                        .iter()
                        .flat_map(|c| c.to_lowercase())
                        .collect();
                    variants(&piece, emit);
                    emit(&piece, 1);
                }
                first = i;
            }
        }
        if first > 0 && first < chars.len() {
            let piece: String = chars[first..]
                .iter()
                .flat_map(|c| c.to_lowercase())
                .collect();
            variants(&piece, emit);
            emit(&piece, 1);
        }
        variants(&full, emit);
        if !full.is_ascii() && chars.len() >= 4 {
            let lowered: Vec<_> = full.chars().collect();
            for pair in lowered.windows(2) {
                emit(&pair.iter().collect::<String>(), 3);
            }
        }
    }
    let mut chars = Vec::new();
    let mut omitted = 0;
    for token in text
        .split(|c: char| c == '_' || !(c.is_alphanumeric() || unicode_ident::is_xid_continue(c)))
    {
        if token.is_empty() {
            continue;
        }
        // Borrow ordinary lowercase words directly from the scan buffer.
        if token.len() <= MAX_WORD && token.bytes().all(|b| b.is_ascii_lowercase()) {
            emit(token, 0);
            variants(token, &mut emit);
            continue;
        }
        chars.extend(token.chars().take(MAX_WORD + 1));
        if chars.len() > MAX_WORD {
            omitted += 1;
        } else {
            word(&chars, &mut emit);
        }
        chars.clear();
    }
    omitted
}

pub(super) fn rank_files(ranked: &mut Vec<FileRank>, weights: &[u32], active: Mask) -> usize {
    for file in ranked.iter_mut() {
        let mut mask = file.path_mask;
        for (i, n) in file.counts.iter().enumerate() {
            if *n > 0 {
                mask.set(i);
            }
        }
        let coverage = mask.intersect(active).count() as u64;
        let tf: u64 = file
            .counts
            .iter()
            .enumerate()
            .filter(|(i, n)| **n > 0 && active.has(*i))
            .map(|(i, n)| weights[i] as u64 * (1 + u32::from((*n).min(8)).ilog2() as u64))
            .sum();
        file.score =
            (tf + file.path_mask.intersect(active).score(weights) * 3) * (coverage + 1) * 1024
                / (8 + file.lines.max(1).ilog2() as u64);
    }
    ranked.retain(|f| f.score > 0);
    ranked.sort_by(|a, b| {
        (std::cmp::Reverse(a.score), &a.path).cmp(&(std::cmp::Reverse(b.score), &b.path))
    });
    let count = ranked.len();
    ranked.truncate(MAX_PARSE_FILES);
    count
}

fn reference<T>(run: impl FnOnce() -> T) -> T {
    REFERENCE.with(|flag| {
        assert!(!flag.replace(true));
        let result = run();
        flag.set(false);
        result
    })
}

fn generated(mut seed: u32, length: usize) -> String {
    let chunks = [
        "a", "RUN", "Bytes", "es", "ed", "ing", "7", "0", "Δ", "Ж", "ю", "ع", "中", "K", "İ", "ς",
        "é", "ß", "２", "²", "а", "𐐀", "न", "𝟠", "\u{301}", "\u{200d}", "·", "_", "__", " ", "🙂",
        "-", "\0", "\r\n", "\t", ".", "/", "=", "’", "!",
    ];
    let mut text = String::new();
    for _ in 0..length {
        seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
        text.push_str(chunks[(seed >> 16) as usize % chunks.len()]);
    }
    text
}

#[test]
fn intent_feature_events_match_original_including_order_multiplicity_and_omissions() {
    let mut scanner = Scanner::default();
    let mut check = |text: &str| {
        let mut expected = Vec::new();
        let omitted = features(text, |word, kind| expected.push((word.to_owned(), kind)));
        let mut actual = Vec::new();
        let skipped = scanner.features(text, |word, kind| actual.push((word.to_owned(), kind)));
        assert_eq!((actual, skipped), (expected, omitted), "{text:?}");
    };
    check("");
    check("XMLHttp2APIAddress_BoxesPassedRunningDance a1ABCd3_4__ABa xXxx testsTestsTests");
    check("İİİ İİİİ KKKKes ΣΕΛΟΣ 中文ABCdef99名 a\u{301}βΓΔxy १२३४ a²b a·z ０X2");
    check("abc\0\0def\r\n___\t__🙂XYZ\u{2028}a𐐀𐐨B9a__Z");
    for n in [63, 64, 65, 127, 128, 129, 4096] {
        for unit in ["x", "Z", "8", "界", "İ", "𐐀"] {
            check(&format!("{}_{}", unit.repeat(n), "x".repeat(n - 1) + unit));
        }
    }
    // Move a multi-byte scalar across byte and machine-word boundaries.
    for prefix in 0..80 {
        check(&format!("{}aİb漢字9CDé𝟘_Σ2Χ", " ".repeat(prefix)));
    }
    for seed in 0..128 {
        check(&generated(seed, 192));
    }
}

#[test]
fn intent_sparse_scoring_matches_dense_counts_masks_and_saturation() {
    let query = (0..160)
        .map(|i| format!("word{i}"))
        .collect::<Vec<_>>()
        .join(" ");
    // Reach both vocabulary caps within the public query length limit.
    let distinct: String = (0..4096)
        .map(|i| {
            if i % 128 == 127 {
                ' '
            } else {
                char::from_u32(0x4e00 + i).unwrap()
            }
        })
        .collect();
    let mut scanner = Scanner::default();
    for description in [
        distinct,
        query.clone(),
        "run running boxes boxe 测试测试 １２３４ İİİİ Test9Run".into(),
        format!("a {} {}", "a".repeat(65), "a".repeat(128)),
        generated(33, 1900),
    ] {
        let vocab = Vocabulary::new(&description);
        let old = reference(|| Vocabulary::new(&description));
        assert_eq!(vocab.lookup, old.lookup);
        assert_eq!(vocab.kinds, old.kinds);
        assert_eq!(vocab.omitted, old.omitted);
        let weights: Vec<_> = (1..=vocab.lookup.len() as u32).collect();
        for sample in [
            query.clone(),
            format!("{} {}", "a".repeat(129), "a".repeat(65)),
            "Test9Run runningRunning boxes 测试测试测试 １２３４".into(),
            generated(7, 550),
            generated(33, 730),
        ] {
            let mut dense = vec![0u16; weights.len()];
            features(&sample, |w, _| {
                if let Some(&i) = old.lookup.get(w) {
                    dense[i] = dense[i].saturating_add(1);
                }
            });
            let mut counts = vec![0; weights.len()];
            let mask = vocab.counts(&mut scanner, &sample, &mut counts);
            assert_eq!(counts, dense);
            assert_eq!(mask, vocab.mask(&mut scanner, &sample));
            let indices: Vec<_> = (0..dense.len()).filter(|&i| dense[i] > 0).collect();
            assert_eq!(mask.indices().collect::<Vec<_>>(), indices);
            assert_eq!(mask.score(&weights), reference(|| mask.score(&weights)));
        }
    }
    let vocab = Vocabulary::new("run");
    let mut counts = [0];
    vocab.counts(&mut scanner, &"runRun ".repeat(32769), &mut counts);
    assert_eq!(counts, [u16::MAX]);
}

fn compare_pages(workspace: &Workspace, mut args: Value, read: usize, scan: usize) -> usize {
    for number in 1..=64 {
        let acquire = || crate::fast::run_with_limits(workspace, args.clone(), read, scan).unwrap();
        let expected = reference(acquire);
        let actual = acquire();
        assert_eq!(actual, expected, "page {number}, {args}");
        assert_eq!(
            crate::display_fast_result(actual.clone()),
            crate::display_fast_result(expected)
        );
        if actual["continuation"].is_null() {
            return number;
        }
        args["cursor"] = actual["continuation"].clone();
    }
    panic!("intent pagination did not terminate");
}

#[test]
fn intent_retrieval_matches_original_scores_order_audits_and_continuations() {
    let dir = tempfile::tempdir().unwrap();
    let put = |path: &str, text: &str| std::fs::write(dir.path().join(path), text).unwrap();
    let workspace = Workspace::new(dir.path()).unwrap();
    put(
        "codec.py",
        "def transform(value):\r\n    # transform grouped addresses 处理记录\r\n    return value\r\n",
    );
    put(
        "checks.py",
        "from codec import transform as run\ndef test_plain(): assert run(1)\ndef test_other():\n    # grouped\n    assert run(2)\n",
    );
    let pair = json!({"intent":"transform grouped addresses 处理记录","max_bytes":8192});
    let acquire = || crate::fast::run(&workspace, pair.clone()).unwrap();
    // Both the declaration and its caller rank. A cold request parses each
    // once, then consumes both trees during ordinary reference admission.
    let (first, attempts, reused) = trace(None, acquire);
    assert_eq!((attempts, reused), (2, 2));
    let (ordinary, attempts, reused) = trace(None, || reference(acquire));
    assert_eq!((attempts, reused), (4, 0));
    assert_eq!(first, ordinary);
    assert_eq!(trace(None, acquire), (first.clone(), 2, 2));
    compare_pages(&workspace, pair.clone(), READ_BYTES, SCAN_BYTES);
    assert_eq!(
        first["get"]["intent"]["first_page"], "implementation_and_test",
        "{first}"
    );

    for i in 0..12 {
        let text = generated(i, 70).replace('\0', " ");
        put(
            &format!("part{i:02}.txt"),
            &format!(
                "queuedMessages HTTP2Server 解析数据\r\n{text}\n{}",
                "z".repeat(145)
            ),
        );
    }
    put("caféSomme.txt", "Only the path contributes.\n");
    put("negative.txt", "an unrelated observation");
    put("broken.py", "def abc(:\n    # 解析数据\n");
    put("nul.py", "queued\0Messages");
    std::fs::write(dir.path().join("invalid.py"), [0xff]).unwrap();
    let tied = json!({"intent":"queued messages http server 解析数据","max_bytes":512});
    assert!(compare_pages(&workspace, tied.clone(), READ_BYTES, SCAN_BYTES) > 1);
    compare_pages(&workspace, tied.clone(), 500, SCAN_BYTES);
    compare_pages(&workspace, tied, READ_BYTES, 1024);
    for description in [
        "café somme".into(),
        "处理记录 grouped".into(),
        "解析数据".into(),
        "notpresent".into(),
        "İ".repeat(MAX_WORD + 1),
        generated(5, 550).replace('\0', " "),
    ] {
        compare_pages(
            &workspace,
            json!({"intent":description,"max_bytes":2048}),
            READ_BYTES,
            SCAN_BYTES,
        );
    }
}

#[test]
fn intent_reverse_only_rejected_bodies_bind_cursor_after_lexical_cutoff() {
    for (bad, leader) in [(0xffu8, true), (0, false)] {
        let dir = tempfile::tempdir().unwrap();
        let mut size = 0;
        for i in 0..4 {
            let extra = if leader && i == 0 { "peach" } else { "" };
            let text = format!(
                "def plum_orchard():\n    # {extra}\n    return '{}'\n",
                "x".repeat(390)
            );
            size += text.len();
            std::fs::write(dir.path().join(format!("a{i}.py")), text).unwrap();
        }
        // The text file stops lexical discovery and is outside Python scope.
        // Reverse traversal can read the smaller module after loading seeds.
        std::fs::write(dir.path().join("middle.txt"), "z".repeat(size + 20)).unwrap();
        let rejected = dir.path().join("z.py");
        std::fs::write(&rejected, [bad, b'a']).unwrap();
        let workspace = Workspace::new(dir.path()).unwrap();
        let args = json!({"intent":"plum orchard peach","max_bytes":1536});
        let acquire = |args, remaining: usize| {
            crate::fast::run_with_limits(&workspace, args, READ_BYTES, 2 * size + remaining)
        };
        let first = acquire(args.clone(), 3).unwrap();
        assert_eq!(first, reference(|| acquire(args.clone(), 3)).unwrap());
        let audit = &first["get"]["intent"];
        assert_eq!(audit["reason"], "scan_budget", "{first}");
        assert_eq!(audit["scanned_files"], 4);
        assert!(audit["skipped"].is_null());
        assert_eq!(audit["ambiguous"], !leader);
        assert_eq!(
            audit["references"]["unresolved"]["unreadable_candidate_source"], 1,
            "{first}"
        );
        assert!(first["continuation"].is_string(), "{first}");
        let mut next = args.clone();
        next["cursor"] = first["continuation"].clone();
        acquire(next.clone(), 3).unwrap();

        // With only one byte left the rejected body cannot be consumed.
        let limited = acquire(args.clone(), 1).unwrap();
        assert!(limited["continuation"].is_string(), "{limited}");
        let mut unread = args;
        unread["cursor"] = limited["continuation"].clone();
        std::fs::write(&rejected, [bad, b'b']).unwrap();
        let ordinary = reference(|| acquire(next.clone(), 3)).unwrap_err();
        let error = acquire(next, 3).unwrap_err();
        assert!(error.contains("stale"));
        assert_eq!(error, ordinary);
        acquire(unread, 1).unwrap();
    }
}

#[test]
fn intent_hit_ranges_preserve_active_terms_first_best_row_and_truncation() {
    let vocab = Vocabulary::new("sunset stone 解析数据");
    let weights = vec![3; vocab.lookup.len()];
    let mut active = Mask::default();
    for (word, &i) in &vocab.lookup {
        if word != "stone" && word != "ston" {
            active.set(i);
        }
    }
    let text = format!(
        "stone\r\n{}解析数据\n",
        "stone sunset\n".repeat(MAX_HIT_LINES)
    );
    let lines = crate::tools::line_ranges(&text);
    let hits = Hits::new(&text, &lines, &vocab, &weights, active);
    assert!(hits.truncated);
    assert_eq!(hits.rows.len(), MAX_HIT_LINES);
    assert_eq!(hits.best(0, lines.len()), Some(1));
    assert_eq!(hits.best(42, 44), Some(42));
    assert_eq!(hits.best(MAX_HIT_LINES + 1, lines.len()), None);
    let mut expected = Mask::default();
    expected.set(vocab.lookup["sunset"]);
    assert_eq!(hits.range(0, lines.len()), expected);
    assert_eq!(hits.range(0, 1), Mask::default());

    // V8 also emits "ston" for "stone". With only the full word inactive,
    // the first row is a hit and consumes one slot of the line budget.
    let mut stem = Mask::default();
    stem.set(vocab.lookup["ston"]);
    let hits = Hits::new(&text, &lines, &vocab, &weights, active.union(stem));
    assert!(hits.truncated);
    assert_eq!(hits.rows.len(), MAX_HIT_LINES);
    assert_eq!(hits.range(0, 1), stem);
    assert_eq!(hits.range(0, lines.len()), expected.union(stem));
    assert_eq!(hits.best(0, lines.len()), Some(1));
    assert_eq!(hits.best(MAX_HIT_LINES, lines.len()), None);
}

#[test]
fn intent_file_scores_and_top_cutoff_match_dense_full_sort() {
    let weights: Vec<u32> = (1..=128).map(|i| 16 * (1 + i % 7)).collect();
    let mut active = Mask::default();
    for i in [0, 1, 63, 64, 127] {
        active.set(i);
    }
    let files = |n: usize| {
        (0..n)
            .rev()
            .map(|i| {
                let mut counts = vec![0; MAX_TERMS];
                let mut content = Mask::default();
                let mut path_mask = Mask::default();
                path_mask.set([0, 7, 64, 127][i % 4]);
                for bit in [1, 7, 63, 64, 127] {
                    let count = [0, 1, 2, 7, 8, 9, u16::MAX][(bit + i) % 7];
                    if count > 0 && i % 5 != 0 {
                        counts[bit] = count;
                        content.set(bit);
                    }
                }
                FileRank {
                    path: format!("file{i:03}"),
                    hash: String::new(),
                    content,
                    path_mask,
                    counts,
                    lines: i % 4,
                    score: 0,
                }
            })
            .collect::<Vec<_>>()
    };
    for n in [0, 1, 8, 9, 300] {
        let mut actual = files(n);
        let mut expected = files(n);
        let count = super::rank_files(&mut actual, &weights, active);
        let old_count = reference(|| rank_files(&mut expected, &weights, active));
        assert_eq!(count, old_count);
        let scores = |files: Vec<FileRank>| {
            files
                .into_iter()
                .map(|f| (f.path, f.score))
                .collect::<Vec<_>>()
        };
        assert_eq!(scores(actual), scores(expected));
    }
}

#[test]
fn intent_reuse_preserves_balanced_candidates_and_exact_budget_boundaries() {
    let dir = tempfile::tempdir().unwrap();
    let w = Workspace::new(dir.path()).unwrap();
    let mut bytes = 0;
    for i in 0..4 {
        let text = format!("def split_grains_{i}():\n    return '{}'\n", "x".repeat(380));
        bytes += text.len();
        std::fs::write(dir.path().join(format!("part{i}.py")), text).unwrap();
    }
    let args = json!({"intent":"split grains","max_bytes":1536});
    let acquire = |read, scan| {
        trace(None, || {
            crate::fast::run_with_limits(&w, args.clone(), read, scan).unwrap()
        })
    };
    let (page, attempts, reused) = acquire(2 * bytes, 2 * bytes);
    assert_eq!((attempts, reused), (4, 4));
    assert_eq!(page["get"]["intent"]["ambiguous"], true);
    for (read, scan, hits) in [
        (2 * bytes, 2 * bytes, 4),
        (2 * bytes - 1, 2 * bytes, 3),
        (2 * bytes, 2 * bytes - 1, 3),
        (bytes, 2 * bytes, 0),
        (2 * bytes, bytes, 0),
    ] {
        assert_eq!(acquire(read, scan).2, hits);
        assert!(compare_pages(&w, args.clone(), read, scan) > 1);
    }
    compare_pages(
        &w,
        json!({"intent":"split grains","max_bytes":1535}),
        READ_BYTES,
        SCAN_BYTES,
    );
}

#[test]
fn intent_reuse_preserves_timeout_windows_and_avoids_a_second_seed_deadline() {
    let dir = tempfile::tempdir().unwrap();
    let w = Workspace::new(dir.path()).unwrap();
    let source = format!(
        "@decorate\r\nasync def gather(data):\r\n{}    # orchard harvest\r\n    return helper(data)\r\ndef helper(x): return x\r\n",
        "    # padding\r\n".repeat(800)
    );
    let path = dir.path().join("fruit.py");
    std::fs::write(&path, &source).unwrap();
    std::fs::write(
        dir.path().join("checks.py"),
        "from fruit import gather as run\nasync def test_empty(): assert await run([]) == []\n",
    )
    .unwrap();
    let args = json!({"intent":"orchard harvest"});
    let acquire = || crate::fast::run(&w, args.clone()).unwrap();
    let (window, _, hits) = trace(Some(1), acquire);
    assert_eq!(hits, 0);
    assert_eq!(window["get"]["intent"]["fallbacks"]["parser_time_limit"], 1);
    assert_eq!(window, trace(Some(1), || reference(acquire)).0);

    let (page, attempts, hits) = trace(None, acquire);
    assert_eq!((attempts, hits), (2, 1));
    assert_eq!(page, reference(acquire));
    assert_eq!(page["get"]["intent"]["first_page"], "implementation_and_test");
    assert!(page["continuation"].is_string(), "{page}");
    let mut next = args.clone();
    next["cursor"] = page["continuation"].clone();
    let resume = || crate::fast::run(&w, next.clone());
    let tail = resume().unwrap();
    assert_eq!(tail, reference(resume).unwrap());

    // In the ordinary two-pass plan the second deadline is the seed again.
    // With reuse the next fresh parse is the unranked caller. Either timeout
    // changes the plan and invalidates the cursor even for unchanged bytes.
    let deferred = trace(Some(2), || reference(acquire)).0;
    assert_eq!(deferred["get"]["intent"]["references"]["seed_deferred"], 1);
    let seed_error = trace(Some(2), || reference(resume)).0.unwrap_err();
    assert!(seed_error.contains("stale"));
    let caller_timeout = trace(Some(2), acquire).0;
    assert_eq!(caller_timeout, trace(Some(3), || reference(acquire)).0);
    assert!(trace(Some(2), resume).0.unwrap_err().contains("stale"));
    std::fs::write(&path, source.replacen("padding", "PADDING", 1)).unwrap();
    let stale = resume().unwrap_err();
    assert!(stale.contains("stale"));
    assert_eq!(stale, reference(resume).unwrap_err());
    std::fs::write(&path, source).unwrap();
    assert_eq!(resume().unwrap(), tail);
}

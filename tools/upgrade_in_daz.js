	function dials(fig) {
		var s = alSnapshot(fig), o = {};
		for (var k in s.morphs) { if (Math.abs(s.morphs[k]) > 0.001) { o[k] = s.morphs[k]; } }
		return o;
	}

	function shot(what, person, name) {
		var it = { out: job.dir + "/" + name + ".png", size: 640, seconds: 40, samples: 300 };
		var cam = camera(what == "head" ? headOf(person) : boxOf([person]), it), g = render(cam, it);
		try { Scene.removeNode(cam); } catch (e) { }
		return g.ok;
	}

	try {
		var cm = App.getContentMgr();
		// this DAZ Studio remembers the folders of earlier runs
		for (var o = cm.getNumContentDirectories() - 1; o >= 0; o--) {
			var old = String(cm.getContentDirectoryPath(o));
			if (/upgtest/.test(old)) { try { cm.removeContentDirectory(old, false); res.notes.push("removed " + old); } catch (eR) { res.notes.push("remove: " + eR); } }
		}
		for (o = 0; o < cm.getNumContentDirectories(); o++) { res.notes.push("library " + cm.getContentDirectoryPath(o)); }
		for (var d = 0; d < job.content_dirs.length; d++) { cm.addContentDirectory(job.content_dirs[d], false); }
		for (var s = 0; s < job.scenes.length; s++) {
			var steps = job.scenes[s], person = null;
			Scene.clear();
			for (var i = 0; i < steps.length; i++) {
				var st = steps[i], r = { scene: s, step: st.name || st.shot || st.dir }, t0 = Date.now();
				try {
					if (st.dir) { cm.addContentDirectory(st.dir, false); } else if (st.shot) { r.ok = shot(st.shot, person, st.out); } else {
						var before = person ? dials(person) : {}, nodes = alNodeSet();
						if (person) { alSelectOnly([person]); }
						r.message = st.open ? String(cm.openFile(st.open, true)) : alLoadDaz(st);
						if (!person) { person = alSceneFigures()[0]; }
						if (st.boxes) {
							r.boxes = {};
							var all = Scene.getNodeList();
							for (var b = 0; b < all.length; b++) {
								if (alIsBone(all[b]) || !all[b].getObject()) { continue; }
								var bx = boxOf([all[b]]);
								if (bx) { r.boxes[alLabel(all[b])] = [bx.lo.x, bx.lo.y, bx.lo.z, bx.hi.x, bx.hi.y, bx.hi.z]; }
							}
						}
						var now = dials(person), nn = newNodes(nodes);
						r.dials = {};
						for (var k in now) { if (now[k] !== before[k]) { r.dials[k] = now[k]; } }
						r.fresh = [];
						for (var n = 0; n < nn.length; n++) {
							var on = "";
							try { on = nn[n].getFollowTarget() ? alLabel(nn[n].getFollowTarget()) : ""; } catch (eF) { }
							r.fresh.push(alLabel(nn[n]) + (on ? " > " + on : ""));
						}
					}
				} catch (e1) { r.error = String(e1); }
				r.seconds = (Date.now() - t0) / 1000;
				res.items.push(r);
				save();
			}
		}
	} catch (e) { res.errors.push(String(e)); }
	res.done = true;
	save();
	if (job.quit) { try { App.delayedExit(); } catch (e5) { MainWindow.close(); } }
})();

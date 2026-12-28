from pathlib import Path

path = Path("soysauce-storage/index.html")
source = path.read_text(encoding="utf-8")

old = '''        if (!saveState()) throw new Error("保存に失敗しました。端末の空き容量を確認してください。");
        updateAdminUI(); renderSiteHeader();
        if (!$("#view-folder").hidden && currentFolderId && folderById(currentFolderId)) renderFolderDetail();
        else { currentFolderId = null; $("#view-home").hidden = false; $("#view-folder").hidden = true; renderFolders($("#search-input").value); }
'''
new = '''        if (!saveState()) throw new Error("保存に失敗しました。端末の空き容量を確認してください。");
        /* Wait for the IndexedDB transaction and verify the exact imported
           snapshot before reporting success. This prevents a reload from
           restoring an older IndexedDB copy after the localStorage mirror
           was updated synchronously. */
        var importedSnapshot = serializeState();
        return idbPutJSON(importedSnapshot).then(function (ok) {
          if (!ok) throw new Error("端末内データベースへの保存に失敗しました。再読み込みせず、空き容量を確認してください。");
          return idbGetJSON();
        }).then(function (verified) {
          if (verified !== importedSnapshot) throw new Error("保存内容の確認に失敗しました。再読み込みせず、もう一度お試しください。");
          lastPersistedJSON = importedSnapshot;
          updateAdminUI(); renderSiteHeader();
          if (!$("#view-folder").hidden && currentFolderId && folderById(currentFolderId)) renderFolderDetail();
          else { currentFolderId = null; $("#view-home").hidden = false; $("#view-folder").hidden = true; renderFolders($("#search-input").value); }
        });
'''
if source.count(old) != 1:
    raise SystemExit(f"Import save block count was {source.count(old)}, expected 1")
source = source.replace(old, new, 1)

old2 = '''            applyImportedDelta(delta); toast("差分を取り込みました。");
          } catch (err) { toast(err && err.message ? err.message : "差分の取り込みに失敗しました。", 5200); }
'''
new2 = '''            applyImportedDelta(delta).then(function () {
              toast("差分を取り込み、端末への保存も確認しました。");
            }).catch(function (err) {
              toast(err && err.message ? err.message : "差分の取り込み・保存に失敗しました。", 5200);
            });
          } catch (err) { toast(err && err.message ? err.message : "差分の取り込みに失敗しました。", 5200); }
'''
if source.count(old2) != 1:
    raise SystemExit(f"Import handler block count was {source.count(old2)}, expected 1")
source = source.replace(old2, new2, 1)

path.write_text(source, encoding="utf-8")
print("Delta import now waits for and verifies IndexedDB persistence.")

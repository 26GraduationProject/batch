"""Execute the setup against a disposable, network-isolated MySQL 8.4 container.

Run: python3 tests/mysql/verify_setup.py [--docker-context CONTEXT]
The container has no host ports/mounts and is removed, including its volume, on exit.
"""
from pathlib import Path
import argparse
import subprocess
import time
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--docker-context')
    parser.add_argument('--image', default='mysql:8.4.9')
    args = parser.parse_args()
    docker = ['docker'] + (['--context', args.docker_context] if args.docker_context else [])
    name = f'inpose-sql-check-{uuid.uuid4().hex[:12]}'
    root = Path(__file__).resolve().parents[2]
    fixture = Path(__file__).with_name('legacy_schema.sql').read_text()
    setup = (root / 'sql/004_setup_recommendation_ai_writer.sql').read_text()
    checks = 0

    def query(sql, *, user='root', error=None):
        command = docker + ['exec', '-i', name, 'mysql', '--no-defaults',
                            '--batch', '--skip-column-names', f'--user={user}']
        if user != 'root':
            command += ['--protocol=TCP', '--host=127.0.0.1']
        result = subprocess.run(command, input=sql, text=True, capture_output=True, timeout=60)
        if error:
            assert result.returncode != 0 and error in result.stderr, result.stderr or result.stdout
        else:
            assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    def check(sql, expected=None, *, user='root', error=None):
        nonlocal checks
        actual = query(sql, user=user, error=error)
        if expected is not None:
            assert actual == expected, (sql, actual, expected)
        checks += 1

    def reset():
        query('DROP DATABASE IF EXISTS inpose; DROP USER IF EXISTS \'aiWriter\'@\'%\';' + fixture)

    try:
        subprocess.run(docker + ['run', '--detach', '--name', name, '--network=none',
                                 '--env', 'MYSQL_ALLOW_EMPTY_PASSWORD=yes', args.image],
                       check=True, stdout=subprocess.DEVNULL, timeout=300)
        deadline = time.monotonic() + 120
        while True:
            ready = subprocess.run(docker + ['exec', name, 'mysqladmin', '--no-defaults',
                                             '--protocol=TCP', '--host=127.0.0.1',
                                             '--user=root', 'ping'], capture_output=True)
            if ready.returncode == 0:
                break
            if time.monotonic() > deadline:
                raise RuntimeError('MySQL did not become ready within 120 seconds')
            time.sleep(1)
        print('MySQL version:', query('SELECT VERSION();'), flush=True)
        reset()
        check(setup)
        check("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='inpose';", '8')
        check("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='inpose' "
              "AND TABLE_NAME IN ('recommendAiGeneration','recommendAiHead','userRecommendList','userProfileCluster');", '4')
        check("SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS "
              "WHERE CONSTRAINT_SCHEMA='inpose' AND CONSTRAINT_TYPE='FOREIGN KEY';", '0')
        check("SELECT COUNT(DISTINCT COLUMN_NAME) FROM information_schema.STATISTICS "
              "WHERE TABLE_SCHEMA='inpose' AND TABLE_NAME='recommendAiGeneration' "
              "AND SEQ_IN_INDEX=1 AND COLUMN_NAME IN ('feedAiModelId','userFeedAiModelId');", '2')
        check('SELECT COUNT(*) FROM inpose.feedCluster WHERE generationId IS NULL AND clusterId=-999;', '2')
        check('SELECT userFeedClusterId,feedClusterId,clusterRank,ratio,generationId '
              'FROM inpose.userFeedCluster ORDER BY userFeedClusterId;',
              '1\t7\t1\t0.333330000000000\tNULL\n2\t7\t1\t0.333330000000000\tNULL\n3\t0\t0\t0.000000000000000\tNULL')
        check("SELECT COUNT(*) FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA='inpose';", '0')
        # Repeating or partially applying this one-time migration must fail before more DDL.
        check(setup, error='New tables already exist')
        check('SELECT COUNT(*) FROM inpose.userFeedCluster;', '3')

        # Exercise the actual legacy uploader statement shapes after the extension.
        check("USE inpose; INSERT INTO feedAiModel (isActive,title,content) VALUES ('false','new','');"
              "INSERT INTO userFeedAiModel (isActive,title,content) VALUES ('false','new','');"
              'INSERT INTO feedCluster (feedId,clusterId,feedAiModelId) VALUES (102,-999,2);'
              'UPDATE feedCluster SET clusterId=2 WHERE feedId=102 AND feedAiModelId=2 AND clusterId=-999;'
              'INSERT INTO userFeedCluster (userId,userFeedAiModelId,feedClusterId,clusterRank,ratio) '
              'VALUES (13,2,2,1,1);'
              'DELETE FROM feedCluster WHERE feedAiModelId=2;'
              'DELETE FROM userFeedCluster WHERE userFeedAiModelId=2;', user='aiWriter')
        check("USE inpose; INSERT INTO recommendAiGeneration "
              '(generationId,surface,feedAiModelId,userFeedAiModelId,bundleId,clusterVersion,clusterK,'
              'featureSnapshotId,servingPolicyVersion,inputManifest) '
              "VALUES ('g1','profile_discovery',1,1,'b1','k3',3,'s1','v1',JSON_OBJECT());"
              'INSERT INTO userProfileCluster (generationId,userId,clusterId,weight,`rank`) '
              "VALUES ('g1',11,0,1,1);"
              'INSERT INTO userFeedCluster (generationId,userId,userFeedAiModelId,clusterId,clusterRank,ratio) '
              "VALUES ('g1',11,1,0,1,1);", user='aiWriter')
        check("UPDATE inpose.recommendAiGeneration SET status='failed' WHERE generationId='g1';", user='aiWriter')
        check("UPDATE inpose.recommendAiGeneration SET bundleId='changed' WHERE generationId='g1';",
              user='aiWriter', error='1143')
        check('SELECT * FROM inpose.userRecommendList;', user='aiWriter', error='1142')
        check('DELETE FROM inpose.userProfileCluster;', user='aiWriter', error='1142')
        check('ALTER TABLE inpose.feedCluster ADD COLUMN forbidden INT;', user='aiWriter', error='1142')
        check("INSERT INTO inpose.feedCluster (generationId,feedId,clusterId,feedAiModelId) "
              "VALUES ('g1',103,0,1);", user='aiWriter', error='3819')
        check('INSERT INTO inpose.userProfileCluster (generationId,userId,clusterId,weight,`rank`) '
              "VALUES ('g1',11,1,0,2);", user='aiWriter', error='3819')
        check('INSERT INTO inpose.userProfileCluster (generationId,userId,clusterId,weight,`rank`) '
              "VALUES ('g1',11,0,1,2);", user='aiWriter', error='1062')
        check('INSERT INTO inpose.userFeedCluster '
              '(generationId,userId,userFeedAiModelId,feedClusterId,clusterId,clusterRank,ratio) '
              "VALUES ('g1',12,1,7,0,1,1);", user='aiWriter', error='3819')
        # With no FKs, cross-table existence/surface checks belong to the future writer/backend.
        check("INSERT INTO inpose.recommendAiHead (surface,generationId) VALUES ('feed_discovery','g1');",
              user='aiWriter')
        check("INSERT INTO inpose.recommendAiHead (surface,experimentKey,experimentArm,generationId) "
              "VALUES ('profile_discovery','fixture','control','missing-generation');", user='aiWriter')
        print('Setup, legacy preservation, writer privileges and generation constraints passed.', flush=True)

        for drift, error in [
            ("DROP USER 'aiWriter'@'%';", 'Existing aiWriter@% account is required'),
            ('ALTER TABLE inpose.userFeedCluster MODIFY ratio DECIMAL(8,6) NOT NULL;',
             'Expected existing userFeedCluster.ratio'),
            ('ALTER TABLE inpose.userFeedCluster DROP INDEX userFeedCluster_user_model_rank_IDX;',
             'Expected existing userFeedCluster_user_model_rank_IDX'),
            ('ALTER TABLE inpose.feedCluster ADD COLUMN generationId VARCHAR(64);',
             'Extension columns already exist'),
        ]:
            reset()
            check(drift + '\n' + setup, error=error)
            check("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='inpose';", '4')
            check("SELECT COUNT(*) FROM information_schema.TABLE_PRIVILEGES "
                  "WHERE TABLE_SCHEMA='inpose';", '0')
        # A previous version may already have been applied under its old table names.
        reset()
        query('CREATE TABLE inpose.recGeneration (generationId VARCHAR(64) PRIMARY KEY);')
        check(setup, error='New tables already exist')
        check("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='inpose';", '5')
        check("SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='inpose' "
              "AND TABLE_NAME='feedCluster' AND COLUMN_NAME='generationId';", '0')
        print(f'{checks} MySQL integration checks passed.', flush=True)
    finally:
        subprocess.run(docker + ['rm', '--force', '--volumes', name],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)


if __name__ == '__main__':
    main()

# Redis Cluster for LLM Gateway

## Overview

This document describes the Redis Cluster implementation for the LLM Gateway, designed to support 10,000+ concurrent users with horizontal scaling and high availability.

## Architecture

### Topology

The Redis Cluster consists of **6 nodes** configured as:
- **3 Master nodes**: Handle write operations and serve hash slots
- **3 Replica nodes**: Provide read scalability and automatic failover

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│  Master 0   │     │  Master 1   │     │  Master 2   │
│ Slots 0-5460│     │Slots 5461-  │     │Slots 10923- │
│             │     │   10922     │     │   16383     │
└──────┬──────┘     └──────┬──────┘     └──────┬──────┘
       │                   │                   │
       │                   │                   │
┌──────▼──────┐     ┌──────▼──────┐     ┌──────▼──────┐
│  Replica 0  │     │  Replica 1  │     │  Replica 2  │
│ (Slave of M0)│    │ (Slave of M1)│    │ (Slave of M2)│
└─────────────┘     └─────────────┘     └─────────────┘
```

### Key Features

1. **Horizontal Scaling**: Data is automatically sharded across 3 master nodes using hash slots (16384 slots total)
2. **High Availability**: Each master has a replica for automatic failover
3. **Read Scalability**: Replicas handle read operations (enabled via `read_from_replicas=True`)
4. **Connection Pooling**: 100 connections per node = 600 total connections
5. **Pod Anti-Affinity**: Pods are distributed across different Kubernetes nodes for fault tolerance
6. **Persistent Storage**: 10GB PersistentVolumeClaim per node for data durability

## Deployment

### Prerequisites

- Kubernetes cluster with at least 3 nodes (for optimal distribution)
- kubectl configured and connected to the cluster
- Storage class available for PersistentVolumeClaims (optional: use `fast-ssd` for better performance)

### Quick Start

```bash
# 1. Deploy Redis Cluster
./k8s/deploy-redis-cluster.sh deploy

# 2. Initialize cluster (creates 3 masters + 3 replicas)
./k8s/deploy-redis-cluster.sh init

# 3. Verify cluster status
./k8s/deploy-redis-cluster.sh status

# 4. Test connectivity
./k8s/deploy-redis-cluster.sh test
```

### Step-by-Step Deployment

#### 1. Deploy StatefulSet

```bash
./k8s/deploy-redis-cluster.sh deploy
```

This will:
- Create `llm-gateway` namespace
- Deploy ConfigMap with Redis Cluster configuration
- Deploy Headless Service for StatefulSet DNS
- Deploy Client Service for application access
- Deploy StatefulSet with 6 replicas
- Wait for all pods to be ready (timeout: 10 minutes)

#### 2. Initialize Cluster

```bash
./k8s/deploy-redis-cluster.sh init
```

This will:
- Wait for all 6 pods to be ready
- Delete any existing initialization job
- Create a new Job to initialize the cluster
- Run `redis-cli --cluster create` with 3 masters and 1 replica each
- Verify cluster health

**Expected output:**
```
[INFO] Initializing Redis Cluster...
[INFO] Creating cluster init job...
job.batch/redis-cluster-init created
[INFO] Waiting for cluster initialization to complete...
job.batch/redis-cluster-init condition met
[INFO] Cluster initialization completed!
```

#### 3. Verify Cluster

```bash
./k8s/deploy-redis-cluster.sh status
```

Check that:
- All 6 pods are running
- StatefulSet shows `6/6` ready replicas
- All PVCs are bound

## Configuration

### Environment Variables

Configure the application to use Redis Cluster mode:

```yaml
# For Kubernetes deployment
env:
  - name: REDIS_MODE
    value: "cluster"
  - name: REDIS_CLUSTER_NODES
    value: "redis-cluster-0.redis-cluster-headless.llm-gateway.svc.cluster.local:6379,redis-cluster-1.redis-cluster-headless.llm-gateway.svc.cluster.local:6379,redis-cluster-2.redis-cluster-headless.llm-gateway.svc.cluster.local:6379"
```

**Alternative (using service DNS):**
```yaml
env:
  - name: REDIS_MODE
    value: "cluster"
  - name: REDIS_CLUSTER_NODES
    value: "redis-cluster:6379"  # Will discover all nodes via gossip protocol
```

### Connection Settings

The `redis_manager.py` is configured with:

```python
RedisCluster(
    startup_nodes=startup_nodes,
    decode_responses=True,
    skip_full_coverage_check=True,      # Allow ops even if some slots are down
    max_connections_per_node=100,       # 100 × 6 nodes = 600 total connections
    socket_timeout=0.2,                 # 200ms timeout
    socket_connect_timeout=0.2,
    socket_keepalive=True,
    retry_on_timeout=True,
    cluster_error_retry_attempts=3,
    read_from_replicas=True,            # Enable reads from replicas
)
```

### Redis Configuration

Key settings in `redis.conf` (see `k8s/redis-cluster.yaml`):

```conf
# Cluster
cluster-enabled yes
cluster-node-timeout 5000
cluster-require-full-coverage no    # Allow reads if some slots are down
cluster-migration-barrier 1

# Memory
maxmemory 2gb
maxmemory-policy allkeys-lru

# Persistence
appendonly yes
appendfsync everysec

# Network
tcp-backlog 511
tcp-keepalive 300
```

## Operations

### Monitoring

#### Check Cluster Status

```bash
./k8s/deploy-redis-cluster.sh status
```

Shows:
- StatefulSet status
- Pod status
- Service endpoints
- PersistentVolumeClaims

#### Check Cluster Info

```bash
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli cluster info
```

Key metrics:
- `cluster_state:ok` - Cluster is healthy
- `cluster_slots_assigned:16384` - All slots assigned
- `cluster_slots_ok:16384` - All slots are healthy
- `cluster_known_nodes:6` - All nodes discovered

#### Check Node Distribution

```bash
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli cluster nodes
```

Shows:
- Node IDs and roles (master/slave)
- Slot distribution
- Node health status
- Replication relationships

### Scaling

#### Scale Replicas

**Warning**: Scaling Redis Cluster requires rebalancing slots. Use with caution.

```bash
# Scale to 9 nodes (3 masters + 6 replicas)
./k8s/deploy-redis-cluster.sh scale 9
```

After scaling up, you need to manually assign the new nodes as replicas:

```bash
# Get new node ID
NEW_NODE_ID=$(kubectl exec -it redis-cluster-6 -n llm-gateway -- redis-cli cluster myid)

# Get master node ID (e.g., master-0)
MASTER_ID=$(kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli cluster myid)

# Make new node a replica of master-0
kubectl exec -it redis-cluster-6 -n llm-gateway -- redis-cli cluster replicate $MASTER_ID
```

#### HorizontalPodAutoscaler

The HPA is configured to scale based on CPU and memory:

```yaml
minReplicas: 6
maxReplicas: 9
metrics:
  - CPU: 70% average utilization
  - Memory: 80% average utilization
```

**Note**: HPA scaling is limited to adding replicas only. Adding new masters requires manual slot rebalancing.

### Failover Testing

Test automatic failover by killing a master pod:

```bash
# Kill master-0
kubectl delete pod redis-cluster-0 -n llm-gateway

# Watch replica promotion
kubectl exec -it redis-cluster-3 -n llm-gateway -- redis-cli cluster nodes
# replica-0 should become master

# Original pod will rejoin as replica
kubectl get pods -n llm-gateway -l app=redis-cluster -w
```

### Backup and Recovery

#### Create Backup

```bash
# Trigger AOF rewrite on all nodes
for i in 0 1 2 3 4 5; do
  kubectl exec redis-cluster-$i -n llm-gateway -- redis-cli BGREWRITEAOF
done

# Copy AOF files from PVCs
kubectl cp llm-gateway/redis-cluster-0:/data/appendonly.aof ./backup/redis-0-appendonly.aof
```

#### Restore from Backup

```bash
# 1. Delete existing cluster
./k8s/deploy-redis-cluster.sh delete

# 2. Copy backup files to PVCs (requires manual PVC mounting)
# ... (implementation depends on storage class)

# 3. Recreate cluster
./k8s/deploy-redis-cluster.sh recreate
```

### Logs

#### View Pod Logs

```bash
# Specific pod
./k8s/deploy-redis-cluster.sh logs redis-cluster-0

# Follow logs
kubectl logs -f redis-cluster-0 -n llm-gateway
```

#### View Init Job Logs

```bash
kubectl logs -n llm-gateway job/redis-cluster-init
```

### Local Access

#### Port Forward

```bash
# Forward port 6379 to localhost:6379
./k8s/deploy-redis-cluster.sh port-forward

# Or specify custom port
./k8s/deploy-redis-cluster.sh port-forward redis-cluster-0 7000
```

Then connect locally:

```bash
redis-cli -c -h localhost -p 6379
127.0.0.1:6379> cluster info
127.0.0.1:6379> cluster nodes
```

**Note**: Use `-c` flag for cluster mode (enables automatic slot redirection).

## Troubleshooting

### Cluster Not Forming

**Symptom**: Init job fails with "Waiting for the cluster to join"

**Causes**:
1. Pods not fully ready
2. Network issues between pods
3. DNS resolution problems

**Solutions**:
```bash
# Check pod status
kubectl get pods -n llm-gateway -l app=redis-cluster

# Check pod logs for errors
kubectl logs redis-cluster-0 -n llm-gateway

# Test DNS resolution
kubectl exec -it redis-cluster-0 -n llm-gateway -- nslookup redis-cluster-1.redis-cluster-headless.llm-gateway.svc.cluster.local

# Delete and recreate
./k8s/deploy-redis-cluster.sh recreate
```

### Cluster State: Fail

**Symptom**: `cluster_state:fail` in cluster info

**Causes**:
1. Some hash slots are not assigned
2. Nodes are unreachable
3. Quorum lost

**Solutions**:
```bash
# Check which slots are missing
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli cluster slots

# Check node connectivity
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli cluster nodes

# Fix missing slots (if any)
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli cluster fix
```

### High Latency

**Symptom**: Slow Redis operations

**Checks**:
1. Network latency between pods and application
2. Memory pressure (check `maxmemory` usage)
3. Disk I/O (AOF fsync latency)
4. CPU throttling

**Solutions**:
```bash
# Check memory stats
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli info memory

# Check latency
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli --latency

# Increase resources in redis-cluster.yaml
resources:
  requests:
    memory: "2Gi"
    cpu: "1000m"
  limits:
    memory: "4Gi"
    cpu: "2000m"

# Apply changes
kubectl apply -f k8s/redis-cluster.yaml
```

### Connection Pool Exhausted

**Symptom**: "Too many connections" or connection timeouts

**Solutions**:
```bash
# Check current connections
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli info clients

# Increase max connections per node in redis_manager.py
max_connections_per_node=200  # Was 100

# Or scale up replicas to distribute load
./k8s/deploy-redis-cluster.sh scale 9
```

### PVC Not Binding

**Symptom**: Pods stuck in Pending state due to PVC

**Solutions**:
```bash
# Check PVC status
kubectl get pvc -n llm-gateway

# Check storage classes
kubectl get storageclass

# Option 1: Specify storage class in redis-cluster.yaml
volumeClaimTemplates:
  - metadata:
      name: data
    spec:
      storageClassName: fast-ssd  # Your storage class

# Option 2: Use local storage (development only)
# ... (not recommended for production)
```

## Performance Tuning

### For High Throughput (10K+ users)

1. **Increase connection pool**:
   ```python
   max_connections_per_node=200  # 1200 total
   ```

2. **Enable read replicas**:
   ```python
   read_from_replicas=True
   ```

3. **Use pipelining for batch operations**:
   ```python
   async with redis_manager.pipeline() as pipe:
       for key, value in batch:
           pipe.set(key, value)
       await pipe.execute()
   ```

4. **Optimize memory**:
   ```conf
   maxmemory 4gb
   maxmemory-policy allkeys-lru
   ```

5. **Tune AOF persistence**:
   ```conf
   appendfsync everysec  # Balance between durability and performance
   # appendfsync no  # Fastest, but less durable
   ```

### For Low Latency

1. **Reduce timeout**:
   ```python
   socket_timeout=0.1  # 100ms
   ```

2. **Use SSD storage** for PVCs

3. **Enable anti-affinity** (already configured)

4. **Monitor network latency** between application and Redis pods

## Migration from Standalone to Cluster

### Step 1: Backup Data

```bash
# Create RDB snapshot
kubectl exec -it redis-standalone -n llm-gateway -- redis-cli BGSAVE

# Copy snapshot
kubectl cp llm-gateway/redis-standalone:/data/dump.rdb ./backup/dump.rdb
```

### Step 2: Deploy Cluster

```bash
./k8s/deploy-redis-cluster.sh deploy
./k8s/deploy-redis-cluster.sh init
```

### Step 3: Migrate Data

```bash
# Copy snapshot to one of the cluster nodes
kubectl cp ./backup/dump.rdb llm-gateway/redis-cluster-0:/data/dump.rdb

# Import data
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli --cluster import redis-cluster-0.redis-cluster-headless.llm-gateway.svc.cluster.local:6379 --cluster-from standalone-host:6379 --cluster-copy --cluster-replace
```

### Step 4: Update Application

```yaml
# Change from standalone mode
env:
  - name: REDIS_MODE
    value: "cluster"  # Was "standalone"
  - name: REDIS_CLUSTER_NODES
    value: "redis-cluster:6379"
```

### Step 5: Verify

```bash
# Test with new cluster
./k8s/deploy-redis-cluster.sh test

# Check data
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli --scan --pattern "*"
```

### Step 6: Decommission Standalone

```bash
kubectl delete deployment redis-standalone -n llm-gateway
kubectl delete svc redis-standalone -n llm-gateway
kubectl delete pvc redis-standalone -n llm-gateway
```

## Best Practices

1. **Always use cluster-aware clients**: Ensure `redis_manager.py` is used with `REDIS_MODE=cluster`

2. **Monitor cluster health**: Set up alerts for `cluster_state:fail`

3. **Regular backups**: Automate AOF backups to external storage

4. **Test failover regularly**: Practice chaos engineering to ensure failover works

5. **Use read replicas**: Enable `read_from_replicas=True` to distribute read load

6. **Avoid KEYS command**: Use SCAN for production (KEYS blocks the server)

7. **Use hash tags for multi-key operations**:
   ```python
   # These keys will be on the same node
   key1 = "user:{123}:profile"
   key2 = "user:{123}:settings"
   ```

8. **Monitor slot coverage**: Ensure all 16384 slots are assigned

9. **Plan capacity**: 2GB per node = 6GB total data (with replication)

10. **Use PodDisruptionBudget**: Already configured to keep at least 4 nodes available during updates

## Testing

### Unit Tests

Unit tests verify Redis Cluster logic without requiring a running cluster:

```bash
# Run Redis Cluster unit tests
pytest tests/unit/test_redis_cluster_unit.py -v
```

**Coverage**:
- Cluster mode detection and configuration parsing
- Staggered expiration calculation logic
- Distributed locking logic
- Redis manager method interfaces
- Mode switching (standalone ↔ cluster)

**Result**: All 19 unit tests pass ✅

### Integration Testing in Kubernetes

Integration testing is performed in the actual Kubernetes deployment environment:

```bash
# 1. Deploy Redis Cluster to Kubernetes
./k8s/deploy-redis-cluster.sh deploy
./k8s/deploy-redis-cluster.sh init

# 2. Verify cluster health
./k8s/deploy-redis-cluster.sh status
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli cluster info
# Should show: cluster_state:ok, cluster_known_nodes:6

# 3. Test connectivity and operations
./k8s/deploy-redis-cluster.sh test

# 4. Test application integration
# Deploy your application with REDIS_MODE=cluster
# Verify logs show successful cluster connection
kubectl logs -f <your-app-pod> -n llm-gateway | grep -i "redis.*cluster"
```

**Manual Testing Commands**:

```bash
# Test basic operations
kubectl exec -it redis-cluster-0 -n llm-gateway -- redis-cli

127.0.0.1:6379> cluster info
127.0.0.1:6379> set test:key "hello cluster"
127.0.0.1:6379> get test:key
127.0.0.1:6379> cluster nodes
127.0.0.1:6379> cluster slots

# Test sharding (keys should route to different nodes)
127.0.0.1:6379> set user:123 "data1"
-> Redirected to slot [5474] located at 172.18.0.2:6379

127.0.0.1:6379> set user:456 "data2"
-> Redirected to slot [10922] located at 172.18.0.5:6379

# Test failover
kubectl delete pod redis-cluster-0 -n llm-gateway
# Watch replica promotion
kubectl get pods -n llm-gateway -l app=redis-cluster -w
```

**Why no local integration tests?**

Local Docker-based Redis Cluster tests have networking complexities (container IPs, port mapping, cluster gossip protocol). It's more practical to test in the actual deployment environment (Kubernetes) where:
- Network configuration matches production
- DNS resolution works correctly
- Failover behavior is realistic
- Performance characteristics are accurate

## References

- [Redis Cluster Specification](https://redis.io/topics/cluster-spec)
- [Redis Cluster Tutorial](https://redis.io/topics/cluster-tutorial)
- [redis-py-cluster Documentation](https://redis-py-cluster.readthedocs.io/)
- [Kubernetes StatefulSets](https://kubernetes.io/docs/concepts/workloads/controllers/statefulset/)

## Support

For issues or questions:
1. Check cluster status: `./k8s/deploy-redis-cluster.sh status`
2. Check logs: `kubectl logs -n llm-gateway -l app=redis-cluster`
3. Review this documentation's Troubleshooting section
4. Contact DevOps team with cluster info output

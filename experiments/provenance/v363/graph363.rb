# frozen_string_literal: true

# One JSON array containing exactly two YAML strings, no case metadata.
require 'json'
require 'psych'
require 'set'

# Restrict the syntax tree explicitly. In particular, keep "on" as a string.
def unpack(node)
  raise 'tags/anchors' if node.tag || node.anchor

  case node
  when Psych::Nodes::Mapping
    node.children.each_slice(2).each_with_object({}) do |(key, value), obj|
      k = unpack(key)
      raise 'duplicate/non-string key' unless k.is_a?(String) && !obj.key?(k)
      obj[k] = unpack(value)
    end
  when Psych::Nodes::Sequence
    node.children.map { |child| unpack(child) }
  when Psych::Nodes::Scalar
    return node.value == 'true' if node.plain && %w[true false].include?(node.value)
    node.value
  else
    raise 'unhandled YAML'
  end
end

def parse(raw)
  docs = Psych.parse_stream(raw).children
  raise 'one document required' unless docs.size == 1
  unpack(docs.first.root)
end

def exact(obj, *keys)
  raise 'unexpected fields' unless obj.is_a?(Hash) && obj.keys.sort == keys.sort
end

def identifier(name)
  raise 'literal required' unless name.is_a?(String) && /\A[A-Za-z][A-Za-z0-9_.-]*\z/.match?(name)
  name
end

def jobs(doc)
  values = doc.fetch('jobs')
  raise 'nonempty jobs' unless values.is_a?(Hash) && !values.empty?
  values.each do |key, job|
    identifier(key)
    raise 'runner' unless job['runs-on'] == 'ubuntu-latest' && job['steps'].is_a?(Array)
  end
  values
end

def senders(doc)
  exact(doc, 'name', 'on', 'permissions', 'jobs')
  raise 'source' unless doc['on'] == 'pull_request' && doc['permissions'] == {'contents' => 'read'}
  identifier(doc['name'])
  jobs(doc).transform_values do |job|
    exact(job, 'if', 'runs-on', 'steps', *(job.key?('needs') ? ['needs'] : []))
    deps = job.fetch('needs', [])
    raise 'dependencies' unless deps.is_a?(Array) && deps.uniq == deps
    raise 'control' unless job['if'] == 'always()' && job['steps'].size == 2
    write, send = job['steps']
    exact(write, 'run')
    exact(send, 'uses', 'continue-on-error', 'with')
    raise 'upload' unless send['uses'] == 'actions/upload-artifact@v4'
    opts = send['with']
    exact(opts, 'name', 'path')
    path = identifier(opts['path'])
    # Recognize one local literal file, never execute the command.
    raise 'file' unless /\Aecho [A-Za-z0-9_-]+ > (.+)\z/.match(write['run'])&.[](1) == path
    soft = send['continue-on-error']
    raise 'tolerance' unless [true, false].include?(soft)
    {name: identifier(opts['name']), soft: soft, needs: deps.to_set}
  end
end

def receivers(doc, source_name)
  exact(doc, 'name', 'on', 'jobs')
  trigger = {'workflow_run' => {'workflows' => [source_name], 'types' => ['completed']}}
  raise 'trigger' unless doc['on'] == trigger
  rights = {}
  targets = []
  jobs(doc).each_value do |job|
    exact(job, 'if', 'runs-on', 'permissions', 'steps')
    match = /\Agithub\.event\.workflow_run\.conclusion == '(success|failure)'\z/.match(job['if'])
    raise 'reader condition' unless match && job['steps'].size == 1
    failed = match[1] == 'failure'
    raise 'overlapping conditions' if rights.key?(failed)
    p = job['permissions']
    exact(p, 'actions', 'contents')
    raise 'permissions' unless p['actions'] == 'read' && %w[read write].include?(p['contents'])
    rights[failed] = p['contents'] == 'write'
    receive = job['steps'].first
    exact(receive, 'uses', 'with')
    raise 'download' unless receive['uses'] == 'actions/download-artifact@v4'
    opts = receive['with']
    exact(opts, 'name', 'path', 'github-token', 'run-id')
    identifier(opts['path'])
    raise 'token' unless opts['github-token'] == '${{ github.token }}'
    raise 'source run' unless opts['run-id'] == '${{ github.event.workflow_run.id }}'
    targets << identifier(opts['name'])
  end
  raise 'not one target with complementary readers' unless targets.uniq.size == 1 && rights.size == 2
  [targets.first, rights]
end

# Each mapping is vertex => set of direct prerequisites. Reject a cycle or missing edge.
def ancestors(dag)
  known = {}
  until known.size == dag.size
    ready = dag.select { |i, deps| !known.key?(i) && deps.all? { |j| known.key?(j) } }
    raise 'cyclic or unresolved dependency' if ready.empty?
    ready.each do |i, deps|
      known[i] = deps.each_with_object(deps.dup) { |j, s| s.merge(known.fetch(j)) }
    end
  end
  known
end

def candidate(values)
  {main: values.include?(true), branch: values.uniq.size == 2}
end

def classify(groups)
  splits = groups.count { |options| options.uniq.size == 2 }
  label = if splits.zero?
            'none'
          elsif splits == groups.size
            'all'
          else
            'mixed'
          end
  {main: groups.flatten.include?(true), branch: splits.positive?, entry: label}
end

# A failed run has at least one non-tolerated failure. Combine at most two
# values per group. No enumeration of execution prefixes or schedules here.
def possible_failures(groups)
  groups.reduce([false]) do |past, current|
    past.product(current).map { |p, q| p || q }.uniq
  end
end

def static_predictions(nodes, target, rights)
  groups = nodes.keys.group_by { |i| nodes[i][:name] }
  raise 'ambiguous publication' unless groups.fetch(target).size == 1
  connected = candidate(rights.values)
  pivot = groups[target].first
  prior = ancestors(nodes.transform_values { |n| n[:needs] })
  # No cycle through several race groups: process entire groups in a
  # topological order to realize any combination of local winners.
  quotient = groups.transform_values do |ids|
    ids.flat_map { |i| nodes[i][:needs].map { |p| nodes.fetch(p)[:name] } }.to_set.delete(nodes[ids.first][:name])
  end
  ancestors(quotient)
  outcomes = groups.transform_values do |ids|
    members = ids.to_set
    winners = ids.select { |i| prior[i].disjoint?(members) }
    winners.map { |w| ids.any? { |i| i != w && !nodes[i][:soft] } }.uniq
  end
  terminal = candidate(possible_failures(outcomes.values).map { |f| rights.fetch(f) })
  before = []
  after = []
  groups.each do |name, ids|
    next if name == target
    if ids.all? { |i| prior[pivot].include?(i) }
      before << outcomes[name]
    elsif ids.all? { |i| prior[i].include?(pivot) }
      after << outcomes[name]
    else
      raise 'group crosses publication cut'
    end
  end
  future = possible_failures(after)
  cut = classify(possible_failures(before).map { |past| future.map { |q| rights.fetch(past || q) } })
  {connected: connected, terminal: terminal, cut: cut}
end

def schedules(nodes, prefix = [], &block)
  return yield(prefix) if prefix.size == nodes.size

  (nodes.keys - prefix).each do |i|
    next unless nodes[i][:needs].all? { |p| prefix.include?(p) }
    schedules(nodes, prefix + [i], &block)
  end
end

# Separate witness calculation using concrete order prefixes. No quotient.
def enumerate(nodes, target, rights)
  futures = Hash.new { |h, k| h[k] = [] }
  count = 0
  schedules(nodes) do |order|
    created = Set.new
    failed = false
    prefix = nil
    order.each_with_index do |i, index|
      label = nodes[i][:name]
      first = created.add?(label)
      failed = true unless first || nodes[i][:soft]
      prefix = order.take(index + 1) if first && label == target
    end
    raise 'unpublished' unless prefix
    futures[prefix] << rights.fetch(failed)
    count += 1
  end
  raise 'no schedule' if count.zero?
  {orders: count, prefixes: futures.size, explicit: classify(futures.values)}
end

raw = JSON.parse(STDIN.read)
raise 'expected two YAML texts' unless raw.is_a?(Array) && raw.size == 2 && raw.all? { |s| s.is_a?(String) }
source, reader = raw.map { |text| parse(text) }
nodes = senders(source)
target, rights = receivers(reader, source['name'])
predicted = static_predictions(nodes, target, rights)
puts JSON.generate(predicted.merge(enumerate(nodes, target, rights)))

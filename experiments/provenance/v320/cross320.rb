# frozen_string_literal: true

# Read each synthetic YAML pair, then check the prefix classification by a
# separate explicit graph with an idle loop on every state.
require 'json'
require 'yaml'

def need(ok, label)
  raise ArgumentError, label unless ok
end

def read_pair(files)
  source, reader = %w[source.yml reader.yml].map do |file|
    raw = YAML.safe_load(files.fetch(file))
    raw['on'] ||= raw.delete(true) # Psych treats the YAML 1.1 key "on" as true.
    raw
  end
  cfg = JSON.parse(files.fetch('settings.json'))
  need(source['on'] == 'pull_request' && cfg['runs'][0]['fork'], 'origin')
  need(reader.dig('on', 'workflow_run') == { 'types' => ['completed'], 'workflows' => [source['name']] }, 'trigger')
  need(%w[disable_cancel_input operation_outcome require_artifact_selection classify_completions].all? { |k| cfg[k] == true }, 'constraints')
  writers = source['jobs']
  need(writers.size == 2 && reader['jobs'].size == 2, 'job counts')
  names = writers.map do |id, job|
    run, send = job.fetch('steps')
    need(run['run'] == "echo #{id} > report.txt", 'creation')
    need(send['uses'] == 'actions/upload-artifact@v4' && send.dig('with', 'path') == 'report.txt', 'upload')
    send.dig('with', 'name')
  end
  need(names.uniq.size == 1, 'same name')
  receivers = {}
  reader['jobs'].each_value do |job|
    gate = job.fetch('if').match(/\Agithub\.event\.workflow_run\.conclusion == '(success|failure)'\z/)
    need(gate && job.dig('permissions', 'actions') == 'read', 'activation')
    get = job.fetch('steps').first
    need(get['uses'] == 'actions/download-artifact@v4' && get.dig('with', 'name') == names.first &&
         get.dig('with', 'run-id') == '${{ github.event.workflow_run.id }}', 'receipt')
    receivers[gate[1]] = job.dig('permissions', 'contents') == 'write'
  end
  need(receivers.size == 2, 'exclusive readers')
  [writers, receivers, cfg.fetch('send_write_tokens')]
end

def graph(writers, receivers, send_token, arm)
  g = Hash.new { |h, k| h[k] = [k] }
  writers.keys.permutation.each do |first, last|
    next if writers[first]['needs']
    need([nil, first].include?(writers[last]['needs']), 'order')
    step = writers[last]['steps'].last
    owners = [first]
    if step.dig('with', 'overwrite')
      owners << last
      owners.delete(first) if arm == 'success'
    end
    owners.each do |owner|
      switch = owner == last || step['continue-on-error'] ? 'success' : 'failure'
      gain = receivers.fetch(switch) &&
             !(send_token && writers[owner].dig('permissions', 'contents') == 'write')
      save = [:saved, first, arm == 'preselected' ? owner : nil]
      finish = [:done, first, owner]
      terminal = [:end, gain]
      g[[:start]] |= [save]
      g[save] |= [finish]
      g[finish] |= [terminal]
      g[terminal]
    end
  end
  g
end

def closure(g, seeds, backwards = false)
  active = seeds
  loop do
    adjacent = if backwards
                 g.keys.select { |s| !(g[s] & active).empty? }
               else
                 active.flat_map { |s| g[s] }
               end
    added = adjacent - active
    return active if added.empty?
    active |= added
  end
end

def classify(g, obs, checkpoint)
  reachable = closure(g, [[:start]])
  ends = reachable.select { |s| s.first == :end }
  y, z = ends.partition { |s| obs == 'receipt' || s.last }
  yes = closure(g, y, true)
  no = closure(g, z, true)
  m = reachable.select { |s| s.first == :done || (checkpoint == 'C' && s.first == :saved) }
  entry = (reachable - m).flat_map { |s| g[s] } & m
  classes = [yes - no, no - yes, yes & no, reachable - (yes | no)]
  trap = closure(g, classes.last, true)
  { 'seen' => !m.empty?, 'all_y' => !m.empty? && (m - classes.first).empty?,
    'entry' => classes.map { |q| !(q & entry).empty? },
    'any' => classes.map { |q| !(q & m).empty? },
    'trap' => !(m & trap).empty?,
    'stall' => (m - ends).any? { |s| g[s].include?(s) } }
end

def validate(files, row)
  spec = read_pair(files)
  %w[optional success preselected].each do |arm|
    g = graph(*spec, arm)
    %w[receipt boundary].product(%w[C D]).each do |obs, phase|
      need(classify(g, obs, phase) == row.dig(arm, obs, phase), [arm, obs, phase].join('/'))
    end
  end
end

export = <<~PYTHON
  from panel320 import data, json
  for k, files, row in data():
      print(json.dumps([k,{n:v.decode() for n,v in files.items()},row]))
PYTHON
n = 0
IO.popen(['python3', '-B', '-c', export], chdir: __dir__) do |stream|
  stream.each_line do |line|
    id, files, row = JSON.parse(line)
    validate(files, row)
    n += 1
  rescue ArgumentError => e
    raise "#{id} #{e}"
  end
end
need($?.success? && n == 960, 'panel')
puts "#{n} settings, three assumptions, two observations and two checkpoints checked"
